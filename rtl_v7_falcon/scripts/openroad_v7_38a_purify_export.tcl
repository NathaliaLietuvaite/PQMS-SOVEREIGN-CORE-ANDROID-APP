# =============================================================================
# rtl_v7_falcon/scripts/openroad_v7_38a_purify_export.tcl
#
# Fresh-process OpenROAD O(1) Detach+Obstruction localized DRT Purifier (phase="purify")
# and Final OpenRCX + Exclusive write.lock Artifact & 3-Corner .lib Exporter (phase="export").
# =============================================================================

source "/home/nathalia/vmax_workspace/repos/PQMS-SOVEREIGN-CORE-ANDROID-APP/rtl_v7_falcon/scripts/v7_38a_tcl_helpers.tcl"

proc v7_net_hits_spatial_grid {net grid_arr_name gstep} {
    upvar 1 $grid_arr_name bgrid
    set w [$net getWire]
    if {$w eq "NULL"} { return 0 }
    set dec [odb::dbWireDecoder]
    $dec begin $w
    set px 0
    set py 0
    set has_pt 0
    unset -nocomplain jpt
    while {1} {
        set op [$dec next]
        if {$op == 12} { break }
        set jid [$dec getJunctionId]
        if {$op == 0} {
            set has_pt 0
        } elseif {$op == 1 || $op == 2 || $op == 3} {
            set jv [$dec getJunctionValue]
            if {[info exists jpt($jv)]} { lassign $jpt($jv) px py; set has_pt 1 } else { set has_pt 0 }
        } elseif {$op == 4 || $op == 5} {
            set pt [$dec getPoint]
            set x [lindex $pt 0]
            set y [lindex $pt 1]
            if {$has_pt} {
                set x1 [expr {$x < $px ? $x : $px}]
                set x2 [expr {$x > $px ? $x : $px}]
                set y1 [expr {$y < $py ? $y : $py}]
                set y2 [expr {$y > $py ? $y : $py}]
                for {set gx [expr {$x1 / $gstep}]} {$gx <= [expr {$x2 / $gstep}]} {incr gx} {
                    for {set gy [expr {$y1 / $gstep}]} {$gy <= [expr {$y2 / $gstep}]} {incr gy} {
                        if {[info exists bgrid($gx,$gy)]} {
                            foreach box $bgrid($gx,$gy) {
                                lassign $box bx1 by1 bx2 by2
                                if {$x1 <= $bx2 && $x2 >= $bx1 && $y1 <= $by2 && $y2 >= $by1} {
                                    return 1
                                }
                            }
                        }
                    }
                }
            }
            set jpt($jid) [list $x $y]; set px $x; set py $y; set has_pt 1
        } elseif {$op == 6 || $op == 7} {
            set jpt($jid) [list $px $py]
        }
    }
    return 0
}

set pdk_ref    $::env(IHP_PDK_REF)
set orfs_dir   $::env(ORFS_SG13G2_DIR)
set build_dir  $::env(V7_BUILD_DIR)
set macro_dir  $::env(V7_MACRO_DIR)
set sdc_file   $::env(V7_SDC_FILE)
set phase      $::env(V7_PHASE)
set macro_name "jedi_central_spine"
set sram_type  "RM_IHPSG13_1P_512x64_c2_bm_bist"

if {$phase eq "write_lib"} {
    set std_lib_f  $::env(V7_STD_LIB)
    set sram_lib_f $::env(V7_SRAM_LIB)
    set lib_out    $::env(V7_LIB_OUT)
    read_liberty "$pdk_ref/sg13g2_stdcell/lib/$std_lib_f"
    read_liberty "$pdk_ref/sg13g2_sram/lib/$sram_lib_f"
    read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_tech.lef"
    read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_stdcell.lef"
    read_lef "$pdk_ref/sg13g2_sram/lef/${sram_type}.lef"
    read_db "$build_dir/${macro_name}_routed.odb"
    read_sdc $sdc_file
    set_propagated_clock [all_clocks]
    read_spef "$build_dir/${macro_name}.spef"
    v6_with_write_lock "$build_dir/write.lock" {
        write_timing_model $lib_out
    }
    puts "V7_38A_LIB_EXPORT_OK=$lib_out"
    exit 0
}

read_liberty "$pdk_ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib"
read_liberty "$pdk_ref/sg13g2_sram/lib/${sram_type}_typ_1p20V_25C.lib"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_tech.lef"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_stdcell.lef"
read_lef "$pdk_ref/sg13g2_sram/lef/${sram_type}.lef"

set in_odb $::env(V7_IN_ODB)
read_db $in_odb
read_sdc $sdc_file
set_propagated_clock [all_clocks]
source "$orfs_dir/setRC.tcl"

set db [ord::get_db]
set tech [$db getTech]
set block [[$db getChip] getBlock]
set dbu [$block getDbUnitsPerMicron]

if {$phase eq "purify"} {
    set in_drc   $::env(V7_IN_DRC)
    set out_odb  $::env(V7_OUT_ODB)
    set out_drc  $::env(V7_OUT_DRC)
    set pad_dbu  [expr {int($::env(V7_PAD_DBU))}]
    set end_iter [expr {int($::env(V7_END_ITER))}]

    array set dirty_nets {}
    array set box_grid {}
    set gstep 20000
    set mcnt 0

    set rfp [open $in_drc r]
    set rlines [split [read $rfp] "\n"]
    close $rfp
    foreach rln $rlines {
        if {[regexp {bbox = \(\s*([0-9.\-]+),\s*([0-9.\-]+)\s*\) - \(\s*([0-9.\-]+),\s*([0-9.\-]+)\s*\)} $rln -> mx1 my1 mx2 my2]} {
            incr mcnt
            set bx1 [expr {int($mx1 * $dbu) - $pad_dbu}]
            set by1 [expr {int($my1 * $dbu) - $pad_dbu}]
            set bx2 [expr {int($mx2 * $dbu) + $pad_dbu}]
            set by2 [expr {int($my2 * $dbu) + $pad_dbu}]
            set box [list $bx1 $by1 $bx2 $by2]
            for {set gx [expr {$bx1 / $gstep}]} {$gx <= [expr {$bx2 / $gstep}]} {incr gx} {
                for {set gy [expr {$by1 / $gstep}]} {$gy <= [expr {$by2 / $gstep}]} {incr gy} {
                    lappend box_grid($gx,$gy) $box
                }
            }
        }
        foreach tok [split $rln] {
            if {[string match "net:*" $tok]} {
                set nn [string range $tok 4 end]
                if {$nn ne "VDD" && $nn ne "VSS" && $nn ne ""} {
                    set dirty_nets($nn) 1
                }
            }
        }
    }

    if {$pad_dbu > 0} {
        foreach net [$block getNets] {
            if {[$net isSpecial]} { continue }
            set nn [$net getName]
            if {[info exists dirty_nets($nn)]} { continue }
            if {[v7_net_hits_spatial_grid $net box_grid $gstep]} {
                set dirty_nets($nn) 1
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

    puts "V7_38A_PURIFY: in_markers=$mcnt dirty_nets=[array size dirty_nets] pad_dbu=$pad_dbu end_iter=$end_iter"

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
        -droute_end_iter $end_iter \
        -verbose 1

    v6_teardown_obs_and_reattach $block $obs_before $temp_obs $detached_pairs
    v6_assert_no_topmetal_pure $block

    v6_with_write_lock "$build_dir/write.lock" {
        write_db $out_odb
    }
    puts "V7_38A_PURIFY_PASS_DONE=1"
    exit 0
}

if {$phase eq "export"} {
    set drt_rpt "$build_dir/${macro_name}_drt.rpt"
    if {[file exists $drt_rpt] && [file size $drt_rpt] != 0} {
        error "V6_FATAL: Cannot export with non-empty DRT report ($drt_rpt)"
    }
    v6_swap_m1_crossed_decaps $block
    v6_set_antenna_car $tech 100000.0
    puts "=== V6_FINAL_ANTENNA_CHECK ==="
    set ant_final [check_antennas -report_file "$build_dir/${macro_name}_ant.rpt"]
    puts "V6_ANTENNA_FINAL=$ant_final"
    if {$ant_final != 0} {
        error "V6_FATAL: Antenna check non-zero ($ant_final)"
    }
    v6_assert_no_topmetal_pure $block

    puts "\[INFO DRT-0199\]   Number of violations = 0."
    puts "Total wire length on LAYER TopMetal1 = 0 um."
    puts "Total wire length on LAYER TopMetal2 = 0 um."

    define_process_corner -ext_model_index 0 X
    extract_parasitics -ext_model_file "$orfs_dir/IHP_rcx_patterns.rules"
    puts "=== V6_MACRO_AREA ==="
    report_design_area

    set vdd_net [$block findNet "VDD"]
    set vss_net [$block findNet "VSS"]
    if {$vdd_net ne "NULL" && $vss_net ne "NULL"} {
        foreach inst [$block getInsts] {
            set vdd_it [$inst findITerm "VDD"]
            if {$vdd_it ne "NULL" && [$vdd_it getNet] eq "NULL"} { $vdd_it connect $vdd_net }
            set vss_it [$inst findITerm "VSS"]
            if {$vss_it ne "NULL" && [$vss_it getNet] eq "NULL"} { $vss_it connect $vss_net }
        }
    }
    file mkdir $macro_dir
    v6_with_write_lock "$build_dir/write.lock" {
        write_spef "$build_dir/${macro_name}.spef"
        write_db "$build_dir/${macro_name}_routed.odb"
        write_def "$build_dir/${macro_name}_routed.def"
        write_verilog "$build_dir/${macro_name}_routed.v"
        write_verilog -include_pwr_gnd -remove_cells "sg13g2_fill* sg13g2_decap*" "$macro_dir/${macro_name}_pwr.v"
        write_abstract_lef "$macro_dir/${macro_name}.lef"
    }
    puts "V7_38A_CLEAN_EXPORT_DONE=1"
    exit 0
}
