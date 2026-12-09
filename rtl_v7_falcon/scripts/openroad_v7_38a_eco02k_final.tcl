# =============================================================================
# rtl_v7_falcon/scripts/openroad_v7_38a_eco02k_final.tcl
#
# Phase "eco02k":
#   Zero-Shift 1:1 sg13g2_fill_8 (3.84 um) -> sg13g2_buf_4 (3.84 um) Oasis ECO
#   across the 8 exact 2-cycle dot_t* setup bottleneck drivers, with strict
#   Metal1/Metal2-only +-0.40 um pin-site neighbor rip-up, setOrient-before-
#   setLocation exact dbBox assertion (0 LEF overlaps), and 100% protection of
#   clock, u_canary, tmr_rep, pad_safe, and sync nets.
#
# Phase "layer_micro_cut":
#   Layer-exact +-pad_dbu surgical micro-cut around any residual DRT markers.
# =============================================================================

source "/home/nathalia/vmax_workspace/repos/PQMS-SOVEREIGN-CORE-ANDROID-APP/rtl_v7_falcon/scripts/v7_38a_tcl_helpers.tcl"

proc v7_is_protected_net {net} {
    if {[$net isSpecial] || [$net isDoNotTouch]} { return 1 }
    if {[$net getSigType] eq "CLOCK"} { return 1 }
    set nn [$net getName]
    if {[string match "*canary*" $nn] || [string match "*tmr_rep*" $nn] || [string match "*pad_safe*" $nn] || [string match "*sync*" $nn]} {
        return 1
    }
    return 0
}

proc v7_expand_drc_layer {mlay} {
    if {$mlay eq "Via1"} { return [list "Metal1" "Metal2"] }
    if {$mlay eq "Via2"} { return [list "Metal2" "Metal3"] }
    if {$mlay eq "Via3"} { return [list "Metal3" "Metal4"] }
    if {$mlay eq "Via4"} { return [list "Metal4" "Metal5"] }
    if {[string match "Metal*" $mlay]} { return [list $mlay] }
    return [list "Metal1" "Metal2" "Metal3" "Metal4" "Metal5"]
}

proc v7_net_hits_layer_boxes {net layer_boxes} {
    set w [$net getWire]
    if {$w eq "NULL"} { return 0 }
    set dec [odb::dbWireDecoder]
    $dec begin $w
    set px 0
    set py 0
    set hp 0
    set cur_lay ""
    unset -nocomplain jpt
    unset -nocomplain jlay
    while {1} {
        set op [$dec next]
        if {$op == 12} { break }
        set jid [$dec getJunctionId]
        if {$op == 0} {
            set cur_lay [[$dec getLayer] getName]
            set hp 0
        } elseif {$op == 1 || $op == 2 || $op == 3} {
            set cur_lay [[$dec getLayer] getName]
            set jv [$dec getJunctionValue]
            if {[info exists jpt($jv)]} {
                lassign $jpt($jv) px py
                set hp 1
            } else {
                set hp 0
            }
        } elseif {$op == 4 || $op == 5} {
            set pt [$dec getPoint]
            set x [lindex $pt 0]
            set y [lindex $pt 1]
            if {$hp} {
                set x1 [expr {$x < $px ? $x : $px}]
                set x2 [expr {$x > $px ? $x : $px}]
                set y1 [expr {$y < $py ? $y : $py}]
                set y2 [expr {$y > $py ? $y : $py}]
                foreach lb $layer_boxes {
                    lassign $lb blay bx1 by1 bx2 by2
                    if {$cur_lay eq $blay && $x1 <= $bx2 && $x2 >= $bx1 && $y1 <= $by2 && $y2 >= $by1} {
                        return 1
                    }
                }
            }
            set jpt($jid) [list $x $y]
            set px $x
            set py $y
            set hp 1
        } elseif {$op == 6} {
            set tv [$dec getVia]
            set bl [[$tv getBottomLayer] getName]
            set tl [[$tv getTopLayer] getName]
            set vx1 [expr {$px - 220}]
            set vy1 [expr {$py - 220}]
            set vx2 [expr {$px + 220}]
            set vy2 [expr {$py + 220}]
            foreach lb $layer_boxes {
                lassign $lb blay bx1 by1 bx2 by2
                if {($bl eq $blay || $tl eq $blay) && $vx1 <= $bx2 && $vx2 >= $bx1 && $vy1 <= $by2 && $vy2 >= $by1} {
                    return 1
                }
            }
            set cur_lay $tl
            set jpt($jid) [list $px $py]
        } elseif {$op == 7} {
            set jpt($jid) [list $px $py]
        }
    }
    return 0
}

proc v7_run_localized_o1_drt {block dirty_arr_name out_drc end_iter} {
    upvar 1 $dirty_arr_name dirty_nets
    set dbu [$block getDbUnitsPerMicron]
    set sx0_um 1157.76
    set sy0_um 194.0
    set sx1_um 1942.24
    set sy1_um 385.34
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
}

set pdk_ref    $::env(IHP_PDK_REF)
set orfs_dir   $::env(ORFS_SG13G2_DIR)
set build_dir  $::env(V7_BUILD_DIR)
set sdc_file   $::env(V7_SDC_FILE)
set phase      $::env(V7_PHASE)
set in_odb     $::env(V7_IN_ODB)
set out_odb    $::env(V7_OUT_ODB)
set out_drc    $::env(V7_OUT_DRC)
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
set block [[$db getChip] getBlock]
set dbu [$block getDbUnitsPerMicron]

if {$phase eq "eco02k"} {
    array set dirty_nets {}
    set layer_boxes {}
    set buf4 [$db findMaster "sg13g2_buf_4"]
    if {$buf4 eq "NULL"} {
        error "V7_FATAL: sg13g2_buf_4 master not found"
    }

    set oasis_specs {
        {_060686_ Y FILLER_0_15_2792  eco02k_buf4_060686 eco02k_n_060686}
        {_079667_ X FILLER_0_121_2911 eco02k_buf4_079667 eco02k_n_079667}
        {_079067_ X FILLER_0_121_3275 eco02k_buf4_079067 eco02k_n_079067}
        {_079801_ Y FILLER_0_20_2995  eco02k_buf4_079801 eco02k_n_079801}
        {_073535_ Y FILLER_0_120_2908 eco02k_buf4_073535 eco02k_n_073535}
        {_078523_ Y FILLER_0_131_2477 eco02k_buf4_078523 eco02k_n_078523}
        {_068390_ Y FILLER_0_49_2298  eco02k_buf4_068390 eco02k_n_068390}
        {_079133_ Y FILLER_0_115_2540 eco02k_buf4_079133 eco02k_n_079133}
    }

    foreach spec $oasis_specs {
        lassign $spec drv_name pin_name fill_name buf_name net_name
        set fill_inst [$block findInst $fill_name]
        set drv_inst  [$block findInst $drv_name]
        if {$fill_inst eq "NULL" || $drv_inst eq "NULL"} {
            error "V7_FATAL: Missing $fill_name or $drv_name"
        }
        if {[[$fill_inst getMaster] getName] ne "sg13g2_fill_8"} {
            error "V7_FATAL: $fill_name is not sg13g2_fill_8"
        }
        if {[$drv_inst isDoNotTouch]} {
            error "V7_FATAL: $drv_name is dont_touch"
        }

        set fori [$fill_inst getOrient]
        set fbb  [$fill_inst getBBox]
        set fx1  [$fbb xMin]
        set fy1  [$fbb yMin]
        set fx2  [$fbb xMax]
        set fy2  [$fbb yMax]

        odb::dbInst_destroy $fill_inst
        set b_inst [odb::dbInst_create $block $buf4 $buf_name]
        $b_inst setOrient $fori
        $b_inst setLocation $fx1 $fy1
        $b_inst setPlacementStatus FIRM
        set nbb [$b_inst getBBox]
        if {[$nbb xMin] != $fx1 || [$nbb yMin] != $fy1 || [$nbb xMax] != $fx2 || [$nbb yMax] != $fy2} {
            error "V7_FATAL: BBox mismatch on $buf_name ([$nbb xMin],[$nbb yMin],[$nbb xMax],[$nbb yMax]) != ($fx1,$fy1,$fx2,$fy2)"
        }

        set out_iterm [$drv_inst findITerm $pin_name]
        if {$out_iterm eq "NULL"} {
            error "V7_FATAL: Missing pin $drv_name/$pin_name"
        }
        set old_net [$out_iterm getNet]
        if {[v7_is_protected_net $old_net]} {
            error "V7_FATAL: Net [$old_net getName] is protected"
        }
        set new_net [odb::dbNet_create $block $net_name]
        $out_iterm disconnect
        $out_iterm connect $new_net
        [$b_inst findITerm "A"] connect $new_net
        [$b_inst findITerm "X"] connect $old_net

        set dirty_nets([$old_net getName]) 1
        set dirty_nets([$new_net getName]) 1

        set bx1 [expr {$fx1 - 400}]
        set by1 [expr {$fy1 - 400}]
        set bx2 [expr {$fx2 + 400}]
        set by2 [expr {$fy2 + 400}]
        lappend layer_boxes [list "Metal1" $bx1 $by1 $bx2 $by2]
        lappend layer_boxes [list "Metal2" $bx1 $by1 $bx2 $by2]
        puts [format "V7_OASIS_INSERTED: %s -> %s at (%.3f, %.3f) ori=%s" $drv_name $buf_name [expr {($fx1+$fx2)/(2.0*$dbu)}] [expr {($fy1+$fy2)/(2.0*$dbu)}] $fori]
    }

    global_connect

    foreach net [$block getNets] {
        if {[v7_is_protected_net $net]} { continue }
        set nn [$net getName]
        if {[info exists dirty_nets($nn)]} { continue }
        if {[v7_net_hits_layer_boxes $net $layer_boxes]} {
            set dirty_nets($nn) 1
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
    puts "V7_ECO02K_OASIS: inserted=8 dirty_nets=[array size dirty_nets]"

    v7_run_localized_o1_drt $block dirty_nets $out_drc 40

    v6_with_write_lock "$build_dir/write.lock" {
        write_db $out_odb
    }
    puts "V7_38A_ECO02K_DONE=1"
    exit 0
}

if {$phase eq "layer_micro_cut"} {
    set in_drc   $::env(V7_IN_DRC)
    set pad_dbu  [expr {int($::env(V7_PAD_DBU))}]
    set end_iter [expr {int($::env(V7_END_ITER))}]

    array set dirty_nets {}
    set layer_boxes {}
    set mcnt 0

    set rfp [open $in_drc r]
    set rlines [split [read $rfp] "\n"]
    close $rfp
    foreach rln $rlines {
        if {[regexp {bbox = \(\s*([0-9.\-]+),\s*([0-9.\-]+)\s*\) - \(\s*([0-9.\-]+),\s*([0-9.\-]+)\s*\)\s+on Layer\s+(\S+)} $rln -> mx1 my1 mx2 my2 mlay]} {
            incr mcnt
            set bx1 [expr {int($mx1 * $dbu) - $pad_dbu}]
            set by1 [expr {int($my1 * $dbu) - $pad_dbu}]
            set bx2 [expr {int($mx2 * $dbu) + $pad_dbu}]
            set by2 [expr {int($my2 * $dbu) + $pad_dbu}]
            foreach elay [v7_expand_drc_layer $mlay] {
                lappend layer_boxes [list $elay $bx1 $by1 $bx2 $by2]
            }
        }
        foreach tok [split $rln] {
            if {[string match "net:*" $tok]} {
                set nn [string range $tok 4 end]
                if {$nn ne "VDD" && $nn ne "VSS" && $nn ne ""} {
                    set mn [$block findNet $nn]
                    if {$mn ne "NULL" && ![v7_is_protected_net $mn]} {
                        set dirty_nets($nn) 1
                    }
                }
            }
        }
    }

    foreach net [$block getNets] {
        if {[v7_is_protected_net $net]} { continue }
        set nn [$net getName]
        if {[info exists dirty_nets($nn)]} { continue }
        if {[v7_net_hits_layer_boxes $net $layer_boxes]} {
            set dirty_nets($nn) 1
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
    puts "V7_38A_LAYER_MICRO_CUT: in_markers=$mcnt dirty_nets=[array size dirty_nets] pad_dbu=$pad_dbu end_iter=$end_iter"

    v7_run_localized_o1_drt $block dirty_nets $out_drc $end_iter

    v6_with_write_lock "$build_dir/write.lock" {
        write_db $out_odb
    }
    puts "V7_38A_LAYER_MICRO_CUT_DONE=1"
    exit 0
}

error "V7_FATAL: Unknown V7_PHASE=$phase"
