# =============================================================================
# rtl_v7_falcon/scripts/openroad_v7_38a_eco02c.tcl
# Final Micro-ECO 02c on verified 02b DRT=0 ODB (u_canary 9.3969 ns UNTOUCHED):
#   A) Buffer _080390_/Y (dot_t06_i[14] 0.285pF / 1.19ns slew bottleneck)
#   B) Insert sg13g2_buf_2 on FAST hold-violated FF /D pins (_064688_, _062640_)
#   C) Localized O(1) Detach+Obstruction DRT -> DRT=0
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

remove_fillers
array set dirty_nets {}

# ECO A: Buffer _080390_/Y (dot_t06_i[14] cone 0.285pF / 1.19ns slew bottleneck)
set buf8 [$db findMaster "sg13g2_buf_8"]
set drv_inst [$block findInst "_080390_"]
if {$drv_inst ne "NULL" && $buf8 ne "NULL"} {
    set y_iterm [$drv_inst findITerm "Y"]
    if {$y_iterm ne "NULL"} {
        set old_net [$y_iterm getNet]
        if {$old_net ne "NULL"} {
            set new_net [odb::dbNet_create $block "eco02c_dot06_buf_in"]
            set b_inst [odb::dbInst_create $block $buf8 "eco02c_buf_dot06_y"]
            set loc [$drv_inst getLocation]
            $b_inst setLocation [lindex $loc 0] [lindex $loc 1]
            $b_inst setOrient [$drv_inst getOrient]
            $b_inst setPlacementStatus PLACED
            $y_iterm disconnect
            $y_iterm connect $new_net
            [$b_inst findITerm "A"] connect $new_net
            [$b_inst findITerm "X"] connect $old_net
            set dirty_nets([$old_net getName]) 1
            set dirty_nets([$new_net getName]) 1
            puts "V7_ECO02C_A: Inserted sg13g2_buf_8 eco02c_buf_dot06_y on _080390_/Y"
        }
    }
}

# ECO B: Insert sg13g2_buf_2 on FAST hold-violated FF /D pins (with dont_touch restore)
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
    set hnet [odb::dbNet_create $block "eco02c_hold_net_${h_cnt}"]
    set hbuf [odb::dbInst_create $block $buf2 "eco02c_hold_buf_${h_cnt}"]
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
puts "V7_ECO02C_B: Inserted $h_cnt sg13g2_buf_2 hold buffers (u_canary UNTOUCHED)"

set_placement_padding -global -left 0 -right 0
detailed_placement
check_placement -verbose
filler_placement {sg13g2_decap_4 sg13g2_fill_8 sg13g2_fill_4 sg13g2_fill_2 sg13g2_fill_1}
global_connect

foreach nn [array names dirty_nets] {
    set dn [$block findNet $nn]
    if {$dn ne "NULL" && ![$dn isSpecial]} {
        set dw [$dn getWire]
        if {$dw ne "NULL"} { odb::dbWire_destroy $dw }
        $dn clearGuides
    }
}
puts "V7_ECO02C_DIRTY_NETS: dirty_nets=[array size dirty_nets]"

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
    -output_drc "$build_dir/${macro_name}_eco02c.drc" \
    -bottom_routing_layer Metal1 \
    -top_routing_layer Metal5 \
    -droute_end_iter 20 \
    -verbose 1

v6_teardown_obs_and_reattach $block $obs_before $temp_obs $detached_pairs
v6_assert_no_topmetal_pure $block

v6_with_write_lock "$build_dir/write.lock" {
    write_db "$build_dir/${macro_name}_eco02c_routed.odb"
}
puts "V7_38A_ECO02C_DONE=1"
exit 0
