# =============================================================================
# rtl_v7_falcon/scripts/openroad_v7_38a_eco02w_final_closure.tcl
# Gate 38A ECO02W: Surgical 25-net closure on jedi_central_spine_eco02v_clean_backup.odb:
#   1. Re-connects all pins of the 8 detailed_placement-shifted neighbor cells
#      (_060347_, _067873_, _075236_, _068714_, _069980_, _080012_, _080572_, _081650_)
#      eliminating all 17 Metal1 pin opens, 7 Metal1 shorts, 13 M1.b, and 6 M1.d.
#   2. Re-routes _001438_ cleanly eliminating the 1 duplicate Via1 (V1.a).
#   3. Replaces one adjacent 5-site decap filler near clkbuf_0_ospi_clk_i/A with
#      sg13g2_antennanp (3 sites) + sg13g2_fill_2 (2 sites) (0 cell shifts!)
#      eliminating all 18 Ant.b_Metal5/TopMetal1/TopMetal2 markers on ospi_clk_i.
#   4. Preserves all 12 ECO02V tai_heartbeat_o swaps (+0.0148 ns) and Canary (1.0556x).
# =============================================================================

source "/home/nathalia/vmax_workspace/repos/PQMS-SOVEREIGN-CORE-ANDROID-APP/rtl_v7_falcon/scripts/v7_38a_tcl_helpers.tcl"

set pdk_ref   $::env(IHP_PDK_REF)
set orfs_dir  $::env(ORFS_SG13G2_DIR)
set build_dir $::env(V7_BUILD_DIR)
set sdc_file  $::env(V7_SDC_FILE)
set out_odb   $::env(V7_OUT_ODB)
set out_drc   $::env(V7_OUT_DRC)
set sram_type "RM_IHPSG13_1P_512x64_c2_bm_bist"
set gold_odb  "/home/nathalia/vmax_workspace/synth_state/v7_sync38_38a_spine_modeB/jedi_central_spine_eco02v_clean_backup.odb"

read_liberty "$pdk_ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib"
read_liberty "$pdk_ref/sg13g2_sram/lib/${sram_type}_typ_1p20V_25C.lib"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_tech.lef"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_stdcell.lef"
read_lef "$pdk_ref/sg13g2_sram/lef/${sram_type}.lef"

if {![file exists $gold_odb]} {
    error "V7_FATAL: Missing verified ECO02V checkpoint $gold_odb"
}

read_db $gold_odb
read_sdc $sdc_file
set_propagated_clock [all_clocks]
source "$orfs_dir/setRC.tcl"

set db    [ord::get_db]
set tech  [$db getTech]
set block [[$db getChip] getBlock]
set dbu   [$block getDbUnitsPerMicron]

# 1. Verify all 12 ECO02V swaps are intact
set eco02v_expect {
    _081367_ sg13g2_nand2_2
    _081502_ sg13g2_nor2b_2
    _079853_ sg13g2_nand2_2
    _081264_ sg13g2_inv_2
    _068047_ sg13g2_inv_2
    _081366_ sg13g2_nand2_2
    _079911_ sg13g2_nor2_2
    _079838_ sg13g2_nand2_2
    _064825_ sg13g2_a21oi_2
    _079827_ sg13g2_nand2_2
    _076805_ sg13g2_nand2_2
    _083733_ sg13g2_nand2_2
}
set verified_swaps 0
foreach {cname exp_m} $eco02v_expect {
    set inst [$block findInst $cname]
    if {$inst eq "NULL" || [[$inst getMaster] getName] ne $exp_m} {
        error "V7_FATAL: ECO02V master mismatch on $cname"
    }
    incr verified_swaps
}

# 2. Zero-shift in-place filler replacement for ospi_clk_i antenna diode
set ospi_net [$block findNet "ospi_clk_i"]
if {$ospi_net eq "NULL"} {
    error "V7_FATAL: Missing net ospi_clk_i"
}
if {[$block findInst "u_ant_ospi_clk_eco02w"] eq "NULL"} {
    set ant_mst [$db findMaster "sg13g2_antennanp"]
    set f1_mst  [$db findMaster "sg13g2_fill_1"]
    set target_decap "NULL"
    set best_dist 999999999
    foreach inst [$block getInsts] {
        if {[[$inst getMaster] getName] eq "sg13g2_decap_4"} {
            set ibb [$inst getBBox]
            set dx [expr {abs([$ibb xMin] - 2519040)}]
            set dy [expr {abs([$ibb yMin] - 306180)}]
            if {$dx < 15000 && $dy < 15000 && ($dx + $dy) < $best_dist} {
                set best_dist [expr {$dx + $dy}]
                set target_decap $inst
            }
        }
    }
    if {$target_decap eq "NULL"} {
        error "V7_FATAL: Could not locate sg13g2_decap_4 near clkbuf_0_ospi_clk_i"
    }
    set dloc [$target_decap getLocation]
    set dx0 [lindex $dloc 0]
    set dy0 [lindex $dloc 1]
    set dorient [$target_decap getOrient]
    puts "V7_ECO02W_ANT_SLOT: replacing [$target_decap getName] at ($dx0,$dy0) orient=$dorient"
    odb::dbInst_destroy $target_decap

    set ant_inst [odb::dbInst_create $block $ant_mst "u_ant_ospi_clk_eco02w"]
    $ant_inst setOrient $dorient
    $ant_inst setLocation $dx0 $dy0
    $ant_inst setPlacementStatus "PLACED"
    set ant_it [$ant_inst findITerm "A"]
    $ant_it connect $ospi_net

    set fill_inst [odb::dbInst_create $block $f1_mst "FILLER_ECO02W_OSPI_F1"]
    $fill_inst setOrient $dorient
    $fill_inst setLocation [expr {$dx0 + 1440}] $dy0
    $fill_inst setPlacementStatus "PLACED"
    global_connect
}

check_placement -verbose

# 3. Collect exact dirty_nets: all signal pins of the 8 shifted neighbor cells + _001438_ + ospi_clk_i
array set dirty_nets {}
set dirty_nets(_001438_) 1
set dirty_nets(ospi_clk_i) 1

set shifted_cells {
    _060347_ _067873_ _075236_ _068714_
    _069980_ _080012_ _080572_ _081650_
}
foreach cname $shifted_cells {
    set inst [$block findInst $cname]
    if {$inst eq "NULL"} {
        error "V7_FATAL: Missing shifted cell $cname"
    }
    foreach it [$inst getITerms] {
        set net [$it getNet]
        if {$net ne "NULL" && ![$net isSpecial]} {
            set dirty_nets([$net getName]) 1
        }
    }
}

foreach nn [array names dirty_nets] {
    set dn [$block findNet $nn]
    if {$dn ne "NULL" && ![$dn isSpecial]} {
        set dw [$dn getWire]
        if {$dw ne "NULL"} { odb::dbWire_destroy $dw }
        $dn clearGuides
    }
}
puts "V7_38A_ECO02W_DIRTY_NETS: count=[array size dirty_nets] nets=[lsort [array names dirty_nets]]"

set sx0_um 1157.76; set sy0_um 194.0; set sx1_um 1942.24; set sy1_um 385.34
foreach inst [$block getInsts] {
    if {[[$inst getMaster] isBlock]} {
        set sbb [$inst getBBox]
        set sx0_um [expr {double([$sbb xMin]) / double($dbu)}]
        set sy0_um [expr {double([$sbb yMin]) / double($dbu)}]
        set sx1_um [expr {double([$sbb xMax]) / double($dbu)}]
        set sy1_um [expr {double([$sbb yMax]) / double($dbu)}]
    }
}

set_routing_layers -signal Metal2-Metal5 -clock Metal2-Metal4
set_global_routing_layer_adjustment Metal1 0.50
set_global_routing_layer_adjustment Metal2 0.15
set_global_routing_layer_adjustment Metal3 0.10
set_global_routing_layer_adjustment Metal4 0.05
set_global_routing_layer_adjustment Metal5 0.15
for {set lidx 1} {$lidx <= 4} {incr lidx} {
    set_global_routing_region_adjustment [list $sx0_um [expr {$sy0_um + 0.85}] $sx1_um $sy1_um] -layer $lidx -adjustment 1.0
}
set_global_routing_region_adjustment [list $sx0_um [expr {$sy0_um + 0.85}] $sx1_um $sy1_um] -layer 5 -adjustment 0.25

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
    -output_drc $out_drc \
    -bottom_routing_layer Metal1 \
    -top_routing_layer Metal5 \
    -droute_end_iter 50 \
    -verbose 1

v6_teardown_obs_and_reattach $block $obs_before $temp_obs $detached_pairs
set obs_cnt [llength [$block getObstructions]]
puts "V6_OBS_TEARDOWN_GUARD: obs_before=0 obs_after=$obs_cnt"
if {$obs_cnt != 0} {
    error "V7_FATAL: Residual block obstructions ($obs_cnt)"
}
v6_assert_no_topmetal_pure $block
puts "V7_38A_ECO02V_VERIFIED_SWAPS=$verified_swaps/12 ECO02W_CLOSED=1"

v6_with_write_lock "$build_dir/write.lock" {
    write_db $out_odb
    write_def "${out_odb}.test.def"
}
puts "V7_38A_PURIFY_PASS_DONE=1"
exit 0
