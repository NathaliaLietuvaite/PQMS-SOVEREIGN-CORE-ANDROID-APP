# =============================================================================
# rtl_v7_falcon/scripts/openroad_v7_38a_inplace_eco.tcl
# Surgical In-Place ECO on verified Stage-02 DRT=0 ODB:
#   A) Buffer _080563_/X (dot_t00_i[66] 0.28pF / 2.32ns slew bottleneck)
#   B) Insert sg13g2_buf_2 on FAST-corner hold-violated FF /D pins
#   C) Swap 9 Canary stages (g_dly[19..27]) dlygate4sd2_1 -> buf_1 (~9.39 ns)
#   D) Localized O(1) Detach+Obstruction DRT on touched nets -> DRT=0 + OpenRCX SPEF
# =============================================================================

source "/home/nathalia/vmax_workspace/repos/PQMS-SOVEREIGN-CORE-ANDROID-APP/rtl_v7_falcon/scripts/v7_38a_tcl_helpers.tcl"

set pdk_ref    $::env(IHP_PDK_REF)
set orfs_dir   $::env(ORFS_SG13G2_DIR)
set build_dir  $::env(V7_BUILD_DIR)
set macro_dir  $::env(V7_MACRO_DIR)
set sdc_file   $::env(V7_SDC_FILE)
set in_odb     $::env(V7_ECO_IN_ODB)
set hold_list  $::env(V7_ECO_HOLD_FFS)
set macro_name "jedi_central_spine"
set sram_type  "RM_IHPSG13_1P_512x64_c2_bm_bist"

read_liberty "$pdk_ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib"
read_liberty "$pdk_ref/sg13g2_sram/lib/${sram_type}_typ_1p20V_25C.lib"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_tech.lef"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_stdcell.lef"
read_lef "$pdk_ref/sg13g2_sram/lef/${sram_type}.lef"

read_db $in_odb
read_sdc $sdc_file
set_propagated_clock [all_clocks]
source "$orfs_dir/setRC.tcl"

set db [ord::get_db]
set tech [$db getTech]
set block [[$db getChip] getBlock]
set dbu [$block getDbUnitsPerMicron]

remove_fillers

array set dirty_nets {}

# ECO A: Buffer _080563_/X (dot_t00_i[66] cone 0.28pF / 2.32ns slew bottleneck)
set buf8 [$db findMaster "sg13g2_buf_8"]
set drv_inst [$block findInst "_080563_"]
if {$drv_inst ne "NULL" && $buf8 ne "NULL"} {
    set x_iterm [$drv_inst findITerm "X"]
    if {$x_iterm ne "NULL"} {
        set old_net [$x_iterm getNet]
        if {$old_net ne "NULL"} {
            set new_net [odb::dbNet_create $block "eco_dot66_buf_in"]
            set b_inst [odb::dbInst_create $block $buf8 "eco_buf_dot66_x"]
            set loc [$drv_inst getLocation]
            $b_inst setLocation [lindex $loc 0] [lindex $loc 1]
            $b_inst setOrient [$drv_inst getOrient]
            $b_inst setPlacementStatus PLACED
            $x_iterm disconnect
            $x_iterm connect $new_net
            [$b_inst findITerm "A"] connect $new_net
            [$b_inst findITerm "X"] connect $old_net
            set dirty_nets([$old_net getName]) 1
            set dirty_nets([$new_net getName]) 1
            puts "V7_ECO_A: Inserted sg13g2_buf_8 eco_buf_dot66_x on _080563_/X"
        }
    }
}

# ECO B: Insert sg13g2_buf_2 on FAST hold-violated FF /D pins
set buf2 [$db findMaster "sg13g2_buf_2"]
set h_cnt 0
foreach ff_name [split $hold_list ","] {
    set ff_name [string trim $ff_name]
    if {$ff_name eq ""} { continue }
    set ff_inst [$block findInst $ff_name]
    if {$ff_inst eq "NULL"} { continue }
    set d_iterm [$ff_inst findITerm "D"]
    if {$d_iterm eq "NULL"} { continue }
    set src_net [$d_iterm getNet]
    if {$src_net eq "NULL" || [$src_net isSpecial]} { continue }
    incr h_cnt
    set hnet [odb::dbNet_create $block "eco_hold_net_${h_cnt}"]
    set hbuf [odb::dbInst_create $block $buf2 "eco_hold_buf_${h_cnt}"]
    set floc [$ff_inst getLocation]
    $hbuf setLocation [lindex $floc 0] [lindex $floc 1]
    $hbuf setOrient [$ff_inst getOrient]
    $hbuf setPlacementStatus PLACED
    $src_net setDoNotTouch 0
    $ff_inst setDoNotTouch 0
    $d_iterm disconnect
    $d_iterm connect $hnet
    [$hbuf findITerm "A"] connect $src_net
    [$hbuf findITerm "X"] connect $hnet
    $src_net setDoNotTouch 1
    $ff_inst setDoNotTouch 1
    $hnet setDoNotTouch 1
    $hbuf setDoNotTouch 1
    set dirty_nets([$src_net getName]) 1
    set dirty_nets([$hnet getName]) 1
}
puts "V7_ECO_B: Inserted $h_cnt sg13g2_buf_2 hold buffers on FAST hold endpoints"

# ECO C: Calibrate u_canary (swap g_dly[19..27] from sg13g2_dlygate4sd2_1 -> sg13g2_buf_1)
set buf1 [$db findMaster "sg13g2_buf_1"]
set c_cnt 0
for {set ci 19} {$ci <= 27} {incr ci} {
    set cname "u_canary__g_dly__${ci}____u_dly_buf"
    set cinst [$block findInst $cname]
    if {$cinst ne "NULL" && $buf1 ne "NULL"} {
        $cinst setDoNotTouch 0
        $cinst swapMaster $buf1
        $cinst setDoNotTouch 1
        foreach it [$cinst getITerms] {
            set cn [$it getNet]
            if {$cn ne "NULL" && ![$cn isSpecial]} {
                set dirty_nets([$cn getName]) 1
            }
        }
        incr c_cnt
    }
}
foreach pat {*tmr_rep* *pad_safe_en* *u_canary* *u_root_icg* *sync_safe* *wgray_sync* *rgray_sync*} {
    catch { set_dont_touch [get_cells -hier $pat] }
    catch { set_dont_touch [get_nets -hier $pat] }
}
puts "V7_ECO_C: Calibrated $c_cnt u_canary stages (g_dly_19_27 -> sg13g2_buf_1) and restored dont_touch"

set_placement_padding -global -left 0 -right 0
detailed_placement
check_placement -verbose
filler_placement {sg13g2_decap_4 sg13g2_fill_8 sg13g2_fill_4 sg13g2_fill_2 sg13g2_fill_1}
global_connect

# Destroy wires only on dirty nets + localized O(1) Detach+Obstruction DRT
foreach nn [array names dirty_nets] {
    set dn [$block findNet $nn]
    if {$dn ne "NULL" && ![$dn isSpecial]} {
        set dw [$dn getWire]
        if {$dw ne "NULL"} { odb::dbWire_destroy $dw }
        $dn clearGuides
    }
}
puts "V7_ECO_DIRTY_NETS: dirty_nets=[array size dirty_nets]"

set_routing_layers -signal Metal2-Metal5 -clock Metal2-Metal4
set_global_routing_layer_adjustment Metal1 0.50
set_global_routing_layer_adjustment Metal2 0.15
set_global_routing_layer_adjustment Metal3 0.10
set_global_routing_layer_adjustment Metal4 0.05
set_global_routing_layer_adjustment Metal5 0.15
global_route -congestion_iterations 50 -allow_congestion -verbose

set obs_before [llength [$block getObstructions]]
v6_detach_and_obstruct_clean_nets $block dirty_nets temp_obs detached_pairs
foreach net [$block getNets] {
    if {![$net isSpecial] && ![info exists dirty_nets([$net getName])]} {
        $net clearGuides
    }
}

set_thread_count 16
detailed_route \
    -output_drc "$build_dir/${macro_name}_eco.drc" \
    -bottom_routing_layer Metal1 \
    -top_routing_layer Metal5 \
    -droute_end_iter 20 \
    -verbose 1

v6_teardown_obs_and_reattach $block $obs_before $temp_obs $detached_pairs
v6_assert_no_topmetal_pure $block

v6_with_write_lock "$build_dir/write.lock" {
    write_db "$build_dir/${macro_name}_eco_routed.odb"
}
puts "V7_38A_ECO_DONE=1"
exit 0
