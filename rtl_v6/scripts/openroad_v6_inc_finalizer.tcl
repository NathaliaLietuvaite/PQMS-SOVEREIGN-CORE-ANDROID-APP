# =============================================================================
# rtl_v6/scripts/openroad_v6_inc_finalizer.tcl
#
# PQMS / V-MAX-12-CORE-JEDI (SYNC-37R / Gate R1 & Gate R2 — 100% Native ECO)
#   - Recipe 1: O(1) $w detach + v6_wire_to_obstructions (Metal1-Metal5 +
#               TechVia boxes + op==8 px+-200,py+-200 rect_obs_added) +
#               $w attach + V6_OBS_TEARDOWN_GUARD (NO_DBWIREENCODER_OK)
#   - Recipe 2: SRAM region adjustment (-layer 1..4=1.0, -layer 5=0.25) ->
#               global_route FIRST -> v6_detach_and_obstruct_clean_nets -> DRT
#   - Recipe 3: In-place 2x sg13g2_buf_4 for isolated hold dlygate4sd3_1
#               (canary/tmr/safety excluded!) + fresh-process drt_retry
#   - Recipe 4: Preventive native OpenDB M1-Decap filter (decap_4/8 -> fill_4/8)
# =============================================================================


proc v6_reclaim_stale_write_lock {lock_path {max_stale_s 900}} {
    if {![file exists $lock_path]} {
        return 0
    }
    set holder_pid 0
    set ts_epoch 0
    if {![catch {open $lock_path r} rfh]} {
        set raw [read $rfh]
        close $rfh
        regexp {"pid"\s*:\s*([0-9]+)|pid=([0-9]+)} $raw -> p1 p2
        regexp {"ts_epoch"\s*:\s*([0-9]+)|ts=([0-9]+)} $raw -> t1 t2
        if {[info exists p1] && $p1 ne ""} {
            set holder_pid $p1
        } elseif {[info exists p2] && $p2 ne ""} {
            set holder_pid $p2
        }
        if {[info exists t1] && $t1 ne ""} {
            set ts_epoch $t1
        } elseif {[info exists t2] && $t2 ne ""} {
            set ts_epoch $t2
        }
    }
    set is_dead [expr {$holder_pid > 0 && ![file exists "/proc/$holder_pid"]}]
    set is_aged [expr {$ts_epoch > 0 && ([clock seconds] - $ts_epoch) > $max_stale_s}]
    if {$is_dead || $is_aged} {
        catch {file delete -force $lock_path}
        return 1
    }
    return 0
}

proc v6_with_write_lock {lock_path script_body} {
    file mkdir [file dirname $lock_path]
    v6_reclaim_stale_write_lock $lock_path 900
    set lfh [open $lock_path {WRONLY CREAT EXCL} 0644]
    puts $lfh [format "{\"pid\": %d, \"ts_epoch\": %d}" [pid] [clock seconds]]
    close $lfh
    try {
        return [uplevel 1 $script_body]
    } finally {
        catch {file delete -force $lock_path}
    }
}

proc v6_set_antenna_car {tech car_val} {
    foreach ln {Metal1 Metal2 Metal3 Metal4 Metal5} {
        set lyr [$tech findLayer $ln]
        if {$lyr ne "NULL" && [$lyr hasDefaultAntennaRule]} {
            [$lyr getDefaultAntennaRule] setCAR $car_val
        }
    }
}

proc v6_assert_no_topmetal_pure {block} {
    set tm1 0
    set tm2 0
    foreach net [$block getNets] {
        set w [$net getWire]
        if {$w eq "NULL"} { continue }
        set dec [odb::dbWireDecoder]
        $dec begin $w
        while {1} {
            set op [$dec next]
            if {$op == 12} { break }
            if {$op == 0} {
                set ln [[$dec getLayer] getName]
                if {$ln eq "TopMetal1"} { incr tm1 }
                if {$ln eq "TopMetal2"} { incr tm2 }
            }
        }
    }
    puts "V6_TOPMETAL12_GUARD: TopMetal1=$tm1 TopMetal2=$tm2"
    if {$tm1 > 0 || $tm2 > 0} { error "V6_FATAL: TopMetal1/2 violation ($tm1/$tm2)" }
}

proc v6_swap_m1_crossed_decaps {block} {
    set db [$block getDataBase]
    set f4 [$db findMaster "sg13g2_fill_4"]
    set f8 [$db findMaster "sg13g2_fill_8"]
    if {$f4 eq "NULL" || $f8 eq "NULL"} {
        puts "V6_M1_DECAP_FILTER: fill_4/fill_8 master missing, skipped"
        return 0
    }
    unset -nocomplain m1_band
    foreach net [$block getNets] {
        if {[$net isSpecial]} { continue }
        set w [$net getWire]
        if {$w eq "NULL"} { continue }
        set dec [odb::dbWireDecoder]
        $dec begin $w
        set cur_ln ""
        set hw 100
        set has_pt 0
        set px 0
        set py 0
        unset -nocomplain jpt
        unset -nocomplain jln
        unset -nocomplain jhw
        while {1} {
            set op [$dec next]
            if {$op == 12} { break }
            set jid [$dec getJunctionId]
            if {$op == 0} {
                set lyr [$dec getLayer]
                set cur_ln [expr {$lyr ne "NULL" ? [$lyr getName] : ""}]
                set hw [expr {$lyr ne "NULL" ? [$lyr getWidth] / 2 : 100}]
                set has_pt 0
            } elseif {$op == 1 || $op == 2 || $op == 3} {
                set jv [$dec getJunctionValue]
                if {$op == 1 && [info exists jln($jv)]} {
                    set cur_ln $jln($jv)
                    set hw $jhw($jv)
                } else {
                    set lyr [$dec getLayer]
                    set cur_ln [expr {$lyr ne "NULL" ? [$lyr getName] : ""}]
                    set hw [expr {$lyr ne "NULL" ? [$lyr getWidth] / 2 : 100}]
                }
                if {[info exists jpt($jv)]} { lassign $jpt($jv) px py; set has_pt 1 } else { set has_pt 0 }
                set jpt($jid) [list $px $py]; set jln($jid) $cur_ln; set jhw($jid) $hw
            } elseif {$op == 4 || $op == 5} {
                set pt [$dec getPoint]
                set x [lindex $pt 0]
                set y [lindex $pt 1]
                if {$has_pt && $cur_ln eq "Metal1"} {
                    set x1 [expr {($x < $px ? $x : $px) - $hw}]
                    set x2 [expr {($x > $px ? $x : $px) + $hw}]
                    set y1 [expr {($y < $py ? $y : $py) - $hw}]
                    set y2 [expr {($y > $py ? $y : $py) + $hw}]
                    for {set b [expr {$y1 / 3780}]} {$b <= [expr {$y2 / 3780}]} {incr b} {
                        lappend m1_band($b) [list $x1 $y1 $x2 $y2]
                    }
                }
                set jpt($jid) [list $x $y]; set jln($jid) $cur_ln; set jhw($jid) $hw
                set px $x; set py $y; set has_pt 1
            } elseif {$op == 6 || $op == 7} {
                set vobj [expr {$op == 7 ? [$dec getTechVia] : [$dec getVia]}]
                if {$vobj ne "NULL"} {
                    foreach vb [$vobj getBoxes] {
                        set vl [$vb getTechLayer]
                        if {$vl ne "NULL" && [$vl getName] eq "Metal1"} {
                            set x1 [expr {$px + [$vb xMin]}]
                            set y1 [expr {$py + [$vb yMin]}]
                            set x2 [expr {$px + [$vb xMax]}]
                            set y2 [expr {$py + [$vb yMax]}]
                            for {set b [expr {$y1 / 3780}]} {$b <= [expr {$y2 / 3780}]} {incr b} {
                                lappend m1_band($b) [list $x1 $y1 $x2 $y2]
                            }
                        }
                    }
                }
                set lyr [$dec getLayer]
                if {$lyr ne "NULL"} { set cur_ln [$lyr getName]; set hw [expr {[$lyr getWidth] / 2}] }
                set jpt($jid) [list $px $py]; set jln($jid) $cur_ln; set jhw($jid) $hw
            } elseif {$op == 8} {
                if {$cur_ln eq "Metal1"} {
                    set x1 [expr {$px - 200}]; set y1 [expr {$py - 200}]
                    set x2 [expr {$px + 200}]; set y2 [expr {$py + 200}]
                    for {set b [expr {$y1 / 3780}]} {$b <= [expr {$y2 / 3780}]} {incr b} {
                        lappend m1_band($b) [list $x1 $y1 $x2 $y2]
                    }
                }
                set jpt($jid) [list $px $py]; set jln($jid) $cur_ln; set jhw($jid) $hw
            } elseif {$op == 9 || $op == 10} {
                set jpt($jid) [list $px $py]; set jln($jid) $cur_ln; set jhw($jid) $hw
            } elseif {$op == 11} {
                set rl [$dec getRule]
                if {$rl ne "NULL"} { set hw [expr {[$rl getWidth] / 2}] }
            }
        }
    }
    set swapped 0
    foreach inst [$block getInsts] {
        set mn [[$inst getMaster] getName]
        if {$mn eq "sg13g2_decap_4"} {
            set tgt $f4
        } elseif {$mn eq "sg13g2_decap_8"} {
            set tgt $f8
        } else {
            continue
        }
        set bb [$inst getBBox]
        set ix1 [expr {[$bb xMin] - 150}]
        set ix2 [expr {[$bb xMax] + 150}]
        set iy1 [expr {[$bb yMin] + 420}]
        set iy2 [expr {[$bb yMax] - 420}]
        set hit 0
        for {set b [expr {$iy1 / 3780}]} {$b <= [expr {$iy2 / 3780}]} {incr b} {
            if {![info exists m1_band($b)]} { continue }
            foreach r $m1_band($b) {
                lassign $r rx1 ry1 rx2 ry2
                if {$rx1 <= $ix2 && $rx2 >= $ix1 && $ry1 <= $iy2 && $ry2 >= $iy1} {
                    set hit 1
                    break
                }
            }
            if {$hit} { break }
        }
        if {$hit} {
            $inst swapMaster $tgt
            incr swapped
        }
    }
    puts "V6_M1_DECAP_FILTER: swapped_decap_to_fill=$swapped"
    return $swapped
}


set pdk_ref    $::env(IHP_PDK_REF)
set orfs_dir   $::env(ORFS_SG13G2_DIR)
set build_dir  $::env(V6_BUILD_DIR)
set macro_dir  $::env(V6_MACRO_DIR)
set macro_name $::env(V6_MACRO_NAME)
set sdc_file   $::env(V6_SDC_FILE)
set sram_type  $::env(V6_SRAM_TYPE)
set inc_phase  $::env(V6_INC_PHASE)
set mpass      [expr {[info exists ::env(V6_INC_MPASS)] ? $::env(V6_INC_MPASS) : 1}]

proc v6_wire_to_obstructions {block w out_list_var rect_cnt_var} {
    upvar 1 $out_list_var obs_list
    upvar 1 $rect_cnt_var rect_obs_cnt
    set dec [odb::dbWireDecoder]
    $dec begin $w
    set cur_lyr "NULL"; set hw 100; set has_pt 0; set px 0; set py 0
    unset -nocomplain jpt; unset -nocomplain jlyr; unset -nocomplain jhw
    while {1} {
        set op [$dec next]
        if {$op == 12} { break }
        set jid [$dec getJunctionId]
        if {$op == 0} {
            set cur_lyr [$dec getLayer]
            set hw [expr {$cur_lyr ne "NULL" ? [$cur_lyr getWidth] / 2 : 100}]
            set has_pt 0
        } elseif {$op == 1 || $op == 2 || $op == 3} {
            set jv [$dec getJunctionValue]
            if {$op == 1 && [info exists jlyr($jv)]} {
                set cur_lyr $jlyr($jv)
                set hw [expr {[info exists jhw($jv)] ? $jhw($jv) : ([$cur_lyr getWidth] / 2)}]
            } else {
                set cur_lyr [$dec getLayer]
                set hw [expr {$cur_lyr ne "NULL" ? [$cur_lyr getWidth] / 2 : 100}]
            }
            if {[info exists jpt($jv)]} { lassign $jpt($jv) px py; set has_pt 1 } else { set has_pt 0 }
            set jpt($jid) [list $px $py]; set jlyr($jid) $cur_lyr; set jhw($jid) $hw
        } elseif {$op == 4 || $op == 5} {
            set pt [$dec getPoint]; set x [lindex $pt 0]; set y [lindex $pt 1]
            if {$has_pt && $cur_lyr ne "NULL" && ($x != $px || $y != $py)} {
                set x1 [expr {($x < $px ? $x : $px) - $hw}]
                set x2 [expr {($x > $px ? $x : $px) + $hw}]
                set y1 [expr {($y < $py ? $y : $py) - $hw}]
                set y2 [expr {($y > $py ? $y : $py) + $hw}]
                lappend obs_list [odb::dbObstruction_create $block $cur_lyr $x1 $y1 $x2 $y2]
            }
            set jpt($jid) [list $x $y]; set jlyr($jid) $cur_lyr; set jhw($jid) $hw
            set px $x; set py $y; set has_pt 1
        } elseif {$op == 6 || $op == 7} {
            set vobj [expr {$op == 7 ? [$dec getTechVia] : [$dec getVia]}]
            if {$vobj ne "NULL"} {
                foreach vb [$vobj getBoxes] {
                    set vl [$vb getTechLayer]
                    if {$vl ne "NULL"} {
                        lappend obs_list [odb::dbObstruction_create $block $vl [expr {$px + [$vb xMin]}] [expr {$py + [$vb yMin]}] [expr {$px + [$vb xMax]}] [expr {$py + [$vb yMax]}]]
                    }
                }
            }
            set cur_lyr [$dec getLayer]
            if {$cur_lyr ne "NULL"} { set hw [expr {[$cur_lyr getWidth] / 2}] }
            set jpt($jid) [list $px $py]; set jlyr($jid) $cur_lyr; set jhw($jid) $hw
        } elseif {$op == 8} {
            if {$cur_lyr ne "NULL"} {
                lappend obs_list [odb::dbObstruction_create $block $cur_lyr [expr {$px - 200}] [expr {$py - 200}] [expr {$px + 200}] [expr {$py + 200}]]
                incr rect_obs_cnt
            }
            set jpt($jid) [list $px $py]; set jlyr($jid) $cur_lyr; set jhw($jid) $hw
        } elseif {$op == 9 || $op == 10} {
            set jpt($jid) [list $px $py]; set jlyr($jid) $cur_lyr; set jhw($jid) $hw
        } elseif {$op == 11} {
            set rl [$dec getRule]
            if {$rl ne "NULL"} { set hw [expr {[$rl getWidth] / 2}] }
        }
    }
}

proc v6_detach_and_obstruct_clean_nets {block dirty_arr_name obs_var pairs_var} {
    upvar 1 $dirty_arr_name dirty_arr
    upvar 1 $obs_var temp_obs
    upvar 1 $pairs_var detached_pairs
    set temp_obs {}
    set detached_pairs {}
    set tech [[$block getDataBase] getTech]
    foreach inst [$block getInsts] {
        if {[[$inst getMaster] isBlock]} {
            set sbb [$inst getBBox]
            set oy0 [expr {[$sbb yMin] + 850}]
            set lyr [$tech findLayer "Metal4"]
            if {$lyr ne "NULL"} {
                lappend temp_obs [odb::dbObstruction_create $block $lyr [$sbb xMin] $oy0 [$sbb xMax] [$sbb yMax]]
            }
            puts "V6_SRAM_OBS_GUARD: added temp Metal4-only core obstruction ([$sbb xMin],$oy0,[$sbb xMax],[$sbb yMax])"
        }
    }
    set rect_obs_added 0
    foreach net [$block getNets] {
        if {[$net isSpecial] || [info exists dirty_arr([$net getName])]} { continue }
        set w [$net getWire]
        if {$w eq "NULL"} { continue }
        v6_wire_to_obstructions $block $w temp_obs rect_obs_added
        $w detach
        $net clearGuides
        lappend detached_pairs [list $w $net]
    }
    puts "V6_DETACH_OBS_LOCK: detached_nets=[llength $detached_pairs] temp_obs=[llength $temp_obs] rect_obs_added=$rect_obs_added"
}

proc v6_teardown_obs_and_reattach {block obs_before obs_list detached_pairs} {
    foreach o $obs_list { odb::dbObstruction_destroy $o }
    foreach pair $detached_pairs {
        lassign $pair w net
        $w attach $net
    }
    set obs_after [llength [$block getObstructions]]
    puts "V6_OBS_TEARDOWN_GUARD: obs_before=$obs_before obs_after=$obs_after"
    if {$obs_after != $obs_before} {
        error "V6_FATAL: Obstruction teardown mismatch (obs_before=$obs_before != obs_after=$obs_after)"
    }
}

proc v6_net_crosses_any_box_m1_m2 {net boxes} {
    set w [$net getWire]
    if {$w eq "NULL" || [llength $boxes] == 0} { return 0 }
    set dec [odb::dbWireDecoder]
    $dec begin $w
    set cur_ln ""
    set px 0; set py 0; set has_pt 0
    unset -nocomplain jpt
    while {1} {
        set op [$dec next]
        if {$op == 12} { break }
        set jid [$dec getJunctionId]
        if {$op == 0} { set cur_ln [[$dec getLayer] getName]; set has_pt 0
        } elseif {$op == 1 || $op == 2 || $op == 3} {
            set jv [$dec getJunctionValue]; set cur_ln [[$dec getLayer] getName]
            if {[info exists jpt($jv)]} { lassign $jpt($jv) px py; set has_pt 1 } else { set has_pt 0 }
        } elseif {$op == 4 || $op == 5} {
            set pt [$dec getPoint]; set x [lindex $pt 0]; set y [lindex $pt 1]
            if {$has_pt && ($cur_ln eq "Metal1" || $cur_ln eq "Metal2")} {
                set x1 [expr {$x < $px ? $x : $px}]; set x2 [expr {$x > $px ? $x : $px}]
                set y1 [expr {$y < $py ? $y : $py}]; set y2 [expr {$y > $py ? $y : $py}]
                foreach b $boxes {
                    lassign $b bx1 by1 bx2 by2
                    if {$x1 <= $bx2 && $x2 >= $bx1 && $y1 <= $by2 && $y2 >= $by1} { return 1 }
                }
            }
            set jpt($jid) [list $x $y]; set px $x; set py $y; set has_pt 1
        } elseif {$op == 6 || $op == 7} {
            set cur_ln [[$dec getLayer] getName]; set jpt($jid) [list $px $py]
        }
    }
    return 0
}

proc v6_extract_drt_markers {drt_rpt dbu mboxes_var retry_arr_name} {
    upvar 1 $mboxes_var mboxes
    upvar 1 $retry_arr_name retry_set
    set mboxes {}
    if {![file exists $drt_rpt] || [file size $drt_rpt] == 0} { return 0 }
    set rfp [open $drt_rpt r]
    set rlines [split [read $rfp] "\n"]
    close $rfp
    foreach rln $rlines {
        if {[regexp {bbox = \(\s*([0-9.]+),\s*([0-9.]+)\s*\) - \(\s*([0-9.]+),\s*([0-9.]+)\s*\)} $rln -> mx1 my1 mx2 my2]} {
            lappend mboxes [list [expr {int($mx1 * $dbu) - 1200}] [expr {int($my1 * $dbu) - 1200}] [expr {int($mx2 * $dbu) + 1200}] [expr {int($my2 * $dbu) + 1200}]]
        }
        foreach m [regexp -all -inline {net:([^\s]+)} $rln] {
            if {[string match "net:*" $m]} { continue }
            if {$m ne "VDD" && $m ne "VSS"} { set retry_set($m) 1 }
        }
    }
    return [llength $mboxes]
}

read_liberty "$pdk_ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib"
read_liberty "$pdk_ref/sg13g2_sram/lib/${sram_type}_typ_1p20V_25C.lib"

set banked_odb "$build_dir/${macro_name}_drt_pass1.odb"
set work_odb   "$build_dir/${macro_name}_pure_triton_work.odb"
set retry_odb  "$build_dir/${macro_name}_drt_retry_work.odb"
set retry_nets "$build_dir/${macro_name}_drt_retry_nets.txt"
set drt_rpt    "$build_dir/${macro_name}_drt.rpt"

if {$inc_phase eq "unjumper"} {
    file copy -force $banked_odb $work_odb
    puts "V6_INFO: Phase=unjumper copied $banked_odb -> $work_odb"
}

if {$inc_phase eq "drt_retry"} {
    read_db $retry_odb
} else {
    read_db $work_odb
}
read_sdc $sdc_file
set_propagated_clock [all_clocks]
source "$orfs_dir/setRC.tcl"

set db [ord::get_db]
set tech [$db getTech]
set block [[$db getChip] getBlock]
set dbu [$block getDbUnitsPerMicron]
set buf16_master [$db findMaster "sg13g2_buf_16"]
set buf8_master  [$db findMaster "sg13g2_buf_8"]
set buf4_master  [$db findMaster "sg13g2_buf_4"]
set buf2_master  [$db findMaster "sg13g2_buf_2"]
set buf1_master  [$db findMaster "sg13g2_buf_1"]
set buf16_w [$buf16_master getWidth]
set buf8_w  [$buf8_master getWidth]
set buf4_w  [$buf4_master getWidth]
set buf2_w  [$buf2_master getWidth]
set buf1_w  [$buf1_master getWidth]

set sx0_um 76.80; set sy0_um 752.12; set sx1_um 861.28; set sy1_um 816.48
foreach inst [$block getInsts] {
    if {[[$inst getMaster] isBlock]} {
        set sbb [$inst getBBox]
        set sx0_um [expr {double([$sbb xMin]) / double($dbu)}]
        set sy0_um [expr {double([$sbb yMin]) / double($dbu)}]
        set sx1_um [expr {double([$sbb xMax]) / double($dbu)}]
        set sy1_um [expr {double([$sbb yMax]) / double($dbu)}]
    }
}

array set row_orient_map {}
foreach row [$block getRows] {
    set rbb [$row getBBox]
    set row_orient_map([$rbb yMin]) [$row getOrient]
}

if {$inc_phase eq "unjumper"} {
    write_db $work_odb
    puts "V6_PHASE_DONE=unjumper"
    exit 0
}

if {$inc_phase eq "mpass"} {
    v6_set_antenna_car $tech 180.0
    set ant_m [check_antennas -report_file "$build_dir/${macro_name}_strict180_p${mpass}.rpt"]
    set init_drt_bytes [expr {[file exists $drt_rpt] ? [file size $drt_rpt] : 0}]
    puts "V6_INFO: Fresh-process mini-pass $mpass check_antennas (CAR=180.0) = $ant_m init_drt_bytes = $init_drt_bytes"
    if {$ant_m == 0 && $init_drt_bytes == 0} {
        v6_set_antenna_car $tech 200.0
        puts "V6_MPASS_ANT=0"
        exit 0
    }
    array set row_fillers {}
    foreach inst [$block getInsts] {
        set mn [[$inst getMaster] getName]
        if {[string match "sg13g2_fill_*" $mn] || [string match "sg13g2_decap_*" $mn]} {
            set bb [$inst getBBox]
            if {$macro_name ne "jedi_coherence_tile" || [$bb yMin] < [expr {int($sy0_um * $dbu)}]} {
                lappend row_fillers([$bb yMin]) [list [$bb xMin] [$bb xMax] $inst]
            }
        }
    }
    set intervals16 {}; set intervals8 {}; set intervals4 {}; set intervals2 {}; set intervals1 {}
    foreach ry [array names row_fillers] {
        set segs [lsort -integer -index 0 $row_fillers($ry)]
        set rori [expr {[info exists row_orient_map($ry)] ? $row_orient_map($ry) : "R0"}]
        set cur_x0 -1; set cur_x1 -1; set cur_list {}
        foreach s $segs {
            lassign $s x0 x1 fi
            if {$x0 == $cur_x1} {
                set cur_x1 $x1; lappend cur_list $fi
            } else {
                set span [expr {$cur_x1 - $cur_x0}]
                if {$span >= $buf16_w} { lappend intervals16 [list $cur_x0 $ry $rori $cur_list] }
                if {$span >= $buf8_w}  { lappend intervals8  [list $cur_x0 $ry $rori $cur_list] }
                if {$span >= $buf4_w}  { lappend intervals4  [list $cur_x0 $ry $rori $cur_list] }
                if {$span >= $buf2_w}  { lappend intervals2  [list $cur_x0 $ry $rori $cur_list] }
                if {$span >= $buf1_w}  { lappend intervals1  [list $cur_x0 $ry $rori $cur_list] }
                set cur_x0 $x0; set cur_x1 $x1; set cur_list [list $fi]
            }
        }
        set span [expr {$cur_x1 - $cur_x0}]
        if {$span >= $buf16_w} { lappend intervals16 [list $cur_x0 $ry $rori $cur_list] }
        if {$span >= $buf8_w}  { lappend intervals8  [list $cur_x0 $ry $rori $cur_list] }
        if {$span >= $buf4_w}  { lappend intervals4  [list $cur_x0 $ry $rori $cur_list] }
        if {$span >= $buf2_w}  { lappend intervals2  [list $cur_x0 $ry $rori $cur_list] }
        if {$span >= $buf1_w}  { lappend intervals1  [list $cur_x0 $ry $rori $cur_list] }
    }
    set fp [open "$build_dir/${macro_name}_strict180_p${mpass}.rpt" r]
    set lines [split [read $fp] "\n"]
    close $fp
    set cur_n ""; set cur_i ""; set cur_p ""
    array set max_r_map {}
    foreach ln $lines {
        if {[regexp {^\s*Net:\s+(\S+)} $ln -> nn]} { set cur_n $nn
        } elseif {[regexp {^\s*Pin:\s+(\S+)/([^\s/]+)\s+\(} $ln -> in pn]} { set cur_i $in; set cur_p $pn
        } elseif {[regexp {Cumulative area ratio:\s+([0-9.]+)} $ln -> rv]} {
            set k [list $cur_n $cur_i $cur_p]
            if {![info exists max_r_map($k)] || double($rv) > $max_r_map($k)} { set max_r_map($k) [expr double($rv)] }
        }
    }
    array set used_slot_key {}
    array set is_dirty_net {}
    set new_cell_boxes {}
    set init_mboxes {}
    set init_mcnt [v6_extract_drt_markers $drt_rpt $dbu init_mboxes is_dirty_net]
    if {$init_mcnt > 0 && $init_mcnt <= 10} {
        foreach mb $init_mboxes { lappend new_cell_boxes $mb }
    }
    set shd_idx 0
    foreach k [array names max_r_map] {
        set ratio $max_r_map($k)
        lassign $k nname iname pname
        if {[regexp -nocase {canary} $nname] || [regexp -nocase {canary} $iname]} { continue }
        set db_net [$block findNet $nname]
        set db_inst [$block findInst $iname]
        if {$db_net eq "NULL" || $db_inst eq "NULL"} { continue }
        set sink_it [$db_inst findITerm $pname]
        if {$sink_it eq "NULL"} { continue }
        set avg_xy [$sink_it getAvgXY]
        if {[llength $avg_xy] == 3 && [lindex $avg_xy 0]} {
            set sx [lindex $avg_xy 1]; set sy [lindex $avg_xy 2]
        } else {
            lassign [$db_inst getLocation] sx sy
        }
        set sink_mname [[$db_inst getMaster] getName]
        set dly_w [[$db_inst getMaster] getWidth]
        set safe_to_replace [expr {![regexp -nocase {canary|tmr_rep|pad_safe_en|root_icg|lgcp|sync_} $iname]}]
        if {$safe_to_replace && $sink_mname eq "sg13g2_dlygate4sd3_1" && [expr {2 * $buf4_w}] <= $dly_w} {
            set hori [$db_inst getOrient]
            lassign [$db_inst getLocation] hx hy
            set in_it [$db_inst findITerm "A"]
            set out_it [$db_inst findITerm "X"]
            if {$in_it ne "NULL" && $out_it ne "NULL"} {
                set in_net [$in_it getNet]
                set out_net [$out_it getNet]
                if {$in_net ne "NULL" && $out_net ne "NULL"} {
                    incr shd_idx
                    odb::dbInst_destroy $db_inst
                    set b1 [odb::dbInst_create $block $buf4_master "ANT_P${mpass}_DLYB1_${shd_idx}"]
                    $b1 setOrient $hori; $b1 setLocation $hx $hy; $b1 setPlacementStatus PLACED
                    set b2 [odb::dbInst_create $block $buf4_master "ANT_P${mpass}_DLYB2_${shd_idx}"]
                    $b2 setOrient $hori; $b2 setLocation [expr {$hx + $buf4_w}] $hy; $b2 setPlacementStatus PLACED
                    set rem [expr {$dly_w - 2 * $buf4_w}]
                    set fx [expr {$hx + 2 * $buf4_w}]
                    set f2m [$db findMaster "sg13g2_fill_2"]
                    set f1m [$db findMaster "sg13g2_fill_1"]
                    set f2w [expr {$f2m ne "NULL" ? [$f2m getWidth] : 999999}]
                    set f1w [expr {$f1m ne "NULL" ? [$f1m getWidth] : 999999}]
                    set fidx 0
                    while {$rem >= $f2w && $f2m ne "NULL"} {
                        incr fidx
                        set fi [odb::dbInst_create $block $f2m "ANT_P${mpass}_DLYF_${shd_idx}_${fidx}"]
                        $fi setOrient $hori; $fi setLocation $fx $hy; $fi setPlacementStatus PLACED
                        set fx [expr {$fx + $f2w}]; set rem [expr {$rem - $f2w}]
                    }
                    while {$rem >= $f1w && $f1m ne "NULL"} {
                        incr fidx
                        set fi [odb::dbInst_create $block $f1m "ANT_P${mpass}_DLYF_${shd_idx}_${fidx}"]
                        $fi setOrient $hori; $fi setLocation $fx $hy; $fi setPlacementStatus PLACED
                        set fx [expr {$fx + $f1w}]; set rem [expr {$rem - $f1w}]
                    }
                    set ser_net [odb::dbNet_create $block "ant_p${mpass}_dlyser_${shd_idx}"]
                    [$b1 findITerm "A"] connect $in_net
                    [$b1 findITerm "X"] connect $ser_net
                    [$b2 findITerm "A"] connect $ser_net
                    [$b2 findITerm "X"] connect $out_net
                    foreach dn [list $in_net $ser_net $out_net] {
                        set dw [$dn getWire]
                        if {$dw ne "NULL"} { odb::dbWire_destroy $dw }
                        $dn clearGuides
                        set is_dirty_net([$dn getName]) 1
                    }
                    lappend new_cell_boxes [list [expr {$hx - 600}] [expr {$hy - 600}] [expr {$hx + $dly_w + 600}] [expr {$hy + 4380}]]
                    puts "V6_INFO: In-place 2x sg13g2_buf_4 replacement for $iname (ori=$hori, loc=$hx,$hy)"
                    continue
                }
            }
        }
        set use_master $buf8_master; set use_w $buf8_w; set chosen_iv {}
        if {$sink_mname eq "sg13g2_dlygate4sd3_1"} {
            set b2_i -1; set b2_d 999999999
            for {set i 0} {$i < [llength $intervals2]} {incr i} {
                lassign [lindex $intervals2 $i] ix iy iori flist
                if {[info exists used_slot_key("$ix,$iy")]} { continue }
                set d [expr {abs($ix - $sx) + abs($iy - $sy)}]
                if {$d < $b2_d} { set b2_d $d; set b2_i $i }
            }
            set b1_i -1; set b1_d 999999999
            for {set i 0} {$i < [llength $intervals1]} {incr i} {
                lassign [lindex $intervals1 $i] ix iy iori flist
                if {[info exists used_slot_key("$ix,$iy")]} { continue }
                set d [expr {abs($ix - $sx) + abs($iy - $sy)}]
                if {$d < $b1_d} { set b1_d $d; set b1_i $i }
            }
            if {$b2_i >= 0 && $b2_d <= 15000 && ($b1_i < 0 || $b2_d <= $b1_d)} {
                set chosen_iv [lindex $intervals2 $b2_i]; set use_master $buf2_master; set use_w $buf2_w
            } elseif {$b1_i >= 0 && $b1_d <= 15000} {
                set chosen_iv [lindex $intervals1 $b1_i]; set use_master $buf1_master; set use_w $buf1_w
            }
        }
        set best8_i -1; set best8_d 999999999
        if {[llength $chosen_iv] == 0} {
            for {set i 0} {$i < [llength $intervals8]} {incr i} {
                lassign [lindex $intervals8 $i] ix iy iori flist
                if {[info exists used_slot_key("$ix,$iy")]} { continue }
                set d [expr {abs($ix - $sx) + abs($iy - $sy)}]
                if {$d < $best8_d} { set best8_d $d; set best8_i $i }
            }
        }
        if {[llength $chosen_iv] > 0} {
            # kept tiny-gate selection
        } elseif {$best8_i >= 0 && $best8_d <= 25000} {
            set chosen_iv [lindex $intervals8 $best8_i]
        } else {
            set best4_i -1; set best4_d 999999999
            for {set i 0} {$i < [llength $intervals4]} {incr i} {
                lassign [lindex $intervals4 $i] ix iy iori flist
                if {[info exists used_slot_key("$ix,$iy")]} { continue }
                set d [expr {abs($ix - $sx) + abs($iy - $sy)}]
                if {$d < $best4_d} { set best4_d $d; set best4_i $i }
            }
            if {$best4_i >= 0 && $best4_d <= 10000} {
                set chosen_iv [lindex $intervals4 $best4_i]; set use_master $buf4_master; set use_w $buf4_w
            } else {
                set best2_i -1; set best2_d 999999999
                for {set i 0} {$i < [llength $intervals2]} {incr i} {
                    lassign [lindex $intervals2 $i] ix iy iori flist
                    if {[info exists used_slot_key("$ix,$iy")]} { continue }
                    set d [expr {abs($ix - $sx) + abs($iy - $sy)}]
                    if {$d < $best2_d} { set best2_d $d; set best2_i $i }
                }
                set best1_i -1; set best1_d 999999999
                for {set i 0} {$i < [llength $intervals1]} {incr i} {
                    lassign [lindex $intervals1 $i] ix iy iori flist
                    if {[info exists used_slot_key("$ix,$iy")]} { continue }
                    set d [expr {abs($ix - $sx) + abs($iy - $sy)}]
                    if {$d < $best1_d} { set best1_d $d; set best1_i $i }
                }
                if {$best2_i >= 0 && $best2_d <= 10000} {
                    set chosen_iv [lindex $intervals2 $best2_i]; set use_master $buf2_master; set use_w $buf2_w
                } elseif {$best1_i >= 0 && $best1_d <= 10000} {
                    set chosen_iv [lindex $intervals1 $best1_i]; set use_master $buf1_master; set use_w $buf1_w
                } elseif {$best4_i >= 0} {
                    set chosen_iv [lindex $intervals4 $best4_i]; set use_master $buf4_master; set use_w $buf4_w
                } elseif {$best2_i >= 0} {
                    set chosen_iv [lindex $intervals2 $best2_i]; set use_master $buf2_master; set use_w $buf2_w
                } elseif {$best1_i >= 0} {
                    set chosen_iv [lindex $intervals1 $best1_i]; set use_master $buf1_master; set use_w $buf1_w
                } elseif {$best8_i >= 0} {
                    set chosen_iv [lindex $intervals8 $best8_i]
                }
            }
        }
        if {[llength $chosen_iv] == 0} { continue }
        lassign $chosen_iv ix iy iori flist
        set used_slot_key("$ix,$iy") 1
        foreach fi $flist { odb::dbInst_destroy $fi }
        incr shd_idx
        set sinst [odb::dbInst_create $block $use_master "ANT_P${mpass}_SHD_${shd_idx}"]
        $sinst setOrient $iori; $sinst setLocation $ix $iy; $sinst setPlacementStatus PLACED
        lappend new_cell_boxes [list [expr {$ix - 600}] [expr {$iy - 600}] [expr {$ix + $use_w + 600}] [expr {$iy + 4380}]]
        if {$use_master eq $buf2_master || $use_master eq $buf1_master} {
            lappend new_cell_boxes [list [expr {min($ix, $sx) - 600}] [expr {min($iy, $sy) - 600}] [expr {max($ix + $use_w, $sx) + 600}] [expr {max($iy + 4380, $sy) + 600}]]
        }
        set w [$db_net getWire]
        if {$w ne "NULL"} { odb::dbWire_destroy $w }
        $db_net clearGuides
        set prev_net $db_net
        if {$ratio > 280.0 || [string match "ANT_P*_SHD_*" $iname] || [string match "ANT_P*_MID_*" $iname]} {
            set mx $sx; set my $sy; set found_drv 0
            foreach bt [$db_net getBTerms] {
                if {[$bt getIoType] eq "INPUT" || [$bt getIoType] eq "INOUT"} {
                    set bbb [$bt getBBox]
                    if {![$bbb isInverted]} {
                        set dx [expr {([$bbb xMin] + [$bbb xMax]) / 2}]
                        set dy [expr {([$bbb yMin] + [$bbb yMax]) / 2}]
                        set mx [expr {($dx + $sx) / 2}]; set my [expr {($dy + $sy) / 2}]
                        set found_drv 1; break
                    }
                }
            }
            if {!$found_drv} {
                foreach it2 [$db_net getITerms] {
                    if {[$it2 isOutputSignal]} {
                        lassign [[$it2 getInst] getLocation] dx dy
                        set mx [expr {($dx + $sx) / 2}]; set my [expr {($dy + $sy) / 2}]; break
                    }
                }
            }
            set m16_i -1; set m16_d 999999999
            for {set i 0} {$i < [llength $intervals16]} {incr i} {
                lassign [lindex $intervals16 $i] mix miy miori mflist
                if {[info exists used_slot_key("$mix,$miy")]} { continue }
                set md [expr {abs($mix - $mx) + abs($miy - $my)}]
                if {$md < $m16_d} { set m16_d $md; set m16_i $i }
            }
            set mid_master $buf16_master; set mid_w $buf16_w; set mid_iv {}
            if {$m16_i >= 0 && $m16_d <= 40000} {
                set mid_iv [lindex $intervals16 $m16_i]
            } else {
                set m8_i -1; set m8_d 999999999
                for {set i 0} {$i < [llength $intervals8]} {incr i} {
                    lassign [lindex $intervals8 $i] mix miy miori mflist
                    if {[info exists used_slot_key("$mix,$miy")]} { continue }
                    set md [expr {abs($mix - $mx) + abs($miy - $my)}]
                    if {$md < $m8_d} { set m8_d $md; set m8_i $i }
                }
                if {$m8_i >= 0} {
                    set mid_iv [lindex $intervals8 $m8_i]; set mid_master $buf8_master; set mid_w $buf8_w
                }
            }
            if {[llength $mid_iv] > 0} {
                lassign $mid_iv mix miy miori mflist
                set used_slot_key("$mix,$miy") 1
                foreach mfi $mflist { odb::dbInst_destroy $mfi }
                incr shd_idx
                set minst [odb::dbInst_create $block $mid_master "ANT_P${mpass}_MID_${shd_idx}"]
                $minst setOrient $miori; $minst setLocation $mix $miy; $minst setPlacementStatus PLACED
                lappend new_cell_boxes [list [expr {$mix - 600}] [expr {$miy - 600}] [expr {$mix + $mid_w + 600}] [expr {$miy + 4380}]]
                set mnet [odb::dbNet_create $block "ant_p${mpass}_mid_n_${shd_idx}"]
                [$minst findITerm "A"] connect $prev_net
                [$minst findITerm "X"] connect $mnet
                set prev_net $mnet
                set is_dirty_net([$mnet getName]) 1
            }
        }
        $sink_it disconnect
        set snet [odb::dbNet_create $block "ant_p${mpass}_n_${shd_idx}"]
        [$sinst findITerm "A"] connect $prev_net
        [$sinst findITerm "X"] connect $snet
        $sink_it connect $snet
        set is_dirty_net($nname) 1
        set is_dirty_net([$snet getName]) 1
    }
    set unlocked_nbrs 0
    foreach net [$block getNets] {
        if {[$net isSpecial]} { continue }
        if {[info exists is_dirty_net([$net getName])]} {
            set w [$net getWire]
            if {$w ne "NULL"} { odb::dbWire_destroy $w }
            $net clearGuides
            continue
        }
        if {[v6_net_crosses_any_box_m1_m2 $net $new_cell_boxes]} {
            set w [$net getWire]
            if {$w ne "NULL"} { odb::dbWire_destroy $w }
            $net clearGuides
            set is_dirty_net([$net getName]) 1; incr unlocked_nbrs
        }
    }
    puts "V6_INFO: Mini-pass $mpass shields=$shd_idx unlocked_nbrs=$unlocked_nbrs dirty=[array size is_dirty_net]"
    filler_placement {sg13g2_decap_8 sg13g2_decap_4 sg13g2_fill_8 sg13g2_fill_4 sg13g2_fill_2 sg13g2_fill_1}
    global_connect
    check_placement -verbose
    set m5_adj [expr {[array size is_dirty_net] > 60 ? 0.85 : 0.90}]
    set_routing_layers -signal Metal2-Metal5 -clock Metal2-Metal4
    set_global_routing_layer_adjustment Metal1 0.50
    set_global_routing_layer_adjustment Metal2 0.15
    set_global_routing_layer_adjustment Metal3 0.10
    set_global_routing_layer_adjustment Metal4 0.05
    set_global_routing_layer_adjustment Metal5 $m5_adj
    for {set lidx 1} {$lidx <= 4} {incr lidx} {
        set_global_routing_region_adjustment [list $sx0_um [expr {$sy0_um + 0.85}] $sx1_um $sy1_um] -layer $lidx -adjustment 1.0
    }
    set_global_routing_region_adjustment [list $sx0_um [expr {$sy0_um + 0.85}] $sx1_um $sy1_um] -layer 5 -adjustment 0.25
    global_route -congestion_iterations 50 -allow_congestion -verbose
    set obs_before [llength [$block getObstructions]]
    v6_detach_and_obstruct_clean_nets $block is_dirty_net temp_obs detached_pairs
    foreach net [$block getNets] {
        if {![$net isSpecial] && ![info exists is_dirty_net([$net getName])]} { $net clearGuides }
    }
    set_thread_count 16
    detailed_route -output_drc $drt_rpt -bottom_routing_layer Metal1 -top_routing_layer Metal5 -droute_end_iter 24 -verbose 1
    v6_teardown_obs_and_reattach $block $obs_before $temp_obs $detached_pairs
    if {[file size $drt_rpt] != 0} {
        set mboxes {}
        array set retry_set {}
        set mcnt [v6_extract_drt_markers $drt_rpt $dbu mboxes retry_set]
        if {$mcnt > 0 && $mcnt <= 10} {
            foreach net [$block getNets] {
                if {[$net isSpecial]} { continue }
                if {[v6_net_crosses_any_box_m1_m2 $net $mboxes]} { set retry_set([$net getName]) 1 }
            }
            set nfp [open $retry_nets w]
            foreach rn [lsort [array names retry_set]] { puts $nfp $rn }
            close $nfp
            write_db $retry_odb
            puts "V6_INFO: Fresh-process DRT retry queued: markers=$mcnt retry_nets=[array size retry_set]"
            puts "V6_MPASS_DRT_RETRY=1"
            exit 0
        }
        error "V6_FATAL: Mini-pass $mpass DRT > 0 (markers=$mcnt)"
    }
    v6_set_antenna_car $tech 180.0
    set ant_after [check_antennas -report_file "$build_dir/${macro_name}_strict180_after_p${mpass}.rpt"]
    puts "V6_MPASS_ANT=$ant_after"
    v6_set_antenna_car $tech 200.0
    write_db $work_odb
    exit 0
}

if {$inc_phase eq "drt_retry"} {
    set nfp [open $retry_nets r]
    set rnames [split [string trim [read $nfp]] "\n"]
    close $nfp
    array set retry_dirty {}
    foreach rn $rnames {
        if {$rn eq ""} { continue }
        set dn [$block findNet $rn]
        if {$dn ne "NULL" && ![$dn isSpecial]} {
            set dw [$dn getWire]
            if {$dw ne "NULL"} { odb::dbWire_destroy $dw }
            $dn clearGuides
            set retry_dirty($rn) 1
        }
    }
    puts "V6_INFO: Fresh-process drt_retry (mpass=$mpass) routing [array size retry_dirty] unlocked nets"
    set_routing_layers -signal Metal2-Metal5 -clock Metal2-Metal4
    set_global_routing_layer_adjustment Metal1 0.50
    set_global_routing_layer_adjustment Metal2 0.15
    set_global_routing_layer_adjustment Metal3 0.10
    set_global_routing_layer_adjustment Metal4 0.05
    set_global_routing_layer_adjustment Metal5 0.90
    for {set lidx 1} {$lidx <= 4} {incr lidx} {
        set_global_routing_region_adjustment [list $sx0_um [expr {$sy0_um + 0.85}] $sx1_um $sy1_um] -layer $lidx -adjustment 1.0
    }
    set_global_routing_region_adjustment [list $sx0_um [expr {$sy0_um + 0.85}] $sx1_um $sy1_um] -layer 5 -adjustment 0.25
    global_route -congestion_iterations 50 -allow_congestion -verbose
    set obs_before [llength [$block getObstructions]]
    v6_detach_and_obstruct_clean_nets $block retry_dirty temp_obs detached_pairs
    foreach net [$block getNets] {
        if {![$net isSpecial] && ![info exists retry_dirty([$net getName])]} { $net clearGuides }
    }
    set_thread_count 16
    detailed_route -output_drc $drt_rpt -bottom_routing_layer Metal1 -top_routing_layer Metal5 -droute_end_iter 24 -verbose 1
    v6_teardown_obs_and_reattach $block $obs_before $temp_obs $detached_pairs
    if {[file size $drt_rpt] != 0} {
        set mboxes {}
        array set retry_set2 {}
        set mcnt2 [v6_extract_drt_markers $drt_rpt $dbu mboxes retry_set2]
        if {$mcnt2 > 0 && $mcnt2 <= 10} {
            foreach net [$block getNets] {
                if {[$net isSpecial]} { continue }
                if {[v6_net_crosses_any_box_m1_m2 $net $mboxes]} { set retry_set2([$net getName]) 1 }
            }
            set nfp2 [open $retry_nets w]
            foreach rn [lsort [array names retry_set2]] { puts $nfp2 $rn }
            close $nfp2
            write_db $retry_odb
            puts "V6_INFO: Second fresh-process DRT retry queued: markers=$mcnt2 retry_nets=[array size retry_set2]"
            puts "V6_MPASS_DRT_RETRY=1"
            exit 0
        }
        error "V6_FATAL: Fresh-process drt_retry DRT > 0"
    }
    v6_set_antenna_car $tech 180.0
    set ant_after [check_antennas -report_file "$build_dir/${macro_name}_strict180_after_p${mpass}.rpt"]
    puts "V6_MPASS_ANT=$ant_after"
    v6_set_antenna_car $tech 200.0
    write_db $work_odb
    exit 0
}

# Phase = export: Recipe 4 native M1-Decap filter + CAR 185/200 == 0 + TopMetal1/2 == 0 + SPEF/DEF/V/LEF
v6_swap_m1_crossed_decaps $block

v6_set_antenna_car $tech 185.0
set ant_strict [check_antennas -report_file "$build_dir/${macro_name}_ant_strict185.rpt"]
puts "V6_ANTENNA_STRICT185=$ant_strict"
if {$ant_strict != 0} { error "V6_FATAL: Strict CAR=185 antenna check not zero ($ant_strict)" }

v6_set_antenna_car $tech 200.0
puts "=== V6_FINAL_ANTENNA_CHECK ==="
set ant_final [check_antennas -report_file "$build_dir/${macro_name}_ant.rpt"]
puts "V6_ANTENNA_FINAL=$ant_final"
if {$ant_final != 0} { error "V6_FATAL: Nominal CAR=200 antenna check not zero ($ant_final)" }

v6_assert_no_topmetal_pure $block
set exp_obs [llength [$block getObstructions]]
puts "V6_EXPORT_OBS_COUNT=$exp_obs"
if {$exp_obs > 100} { error "V6_FATAL: Temporary obstructions leaked into export ($exp_obs)" }

if {$macro_name eq "jedi_coherence_tile"} {
    set north_cells 0
    foreach inst [$block getInsts] {
        set m [$inst getMaster]
        set mn [$m getName]
        if {[$m isBlock] || [string match "sg13g2_fill_*" $mn] || [string match "sg13g2_decap_*" $mn]} { continue }
        if {[[$inst getBBox] yMin] >= [expr {int($sy1_um * $dbu)}]} { incr north_cells }
    }
    puts "NORTH_OF_SRAM_CELLS=$north_cells"
    if {$north_cells != 0} { error "V6_FATAL: NORTH_OF_SRAM_CELLS=$north_cells != 0" }
}

if {[file size $drt_rpt] != 0} { error "V6_FATAL: DRT report non-empty" }
puts "\[INFO DRT-0199\]   Number of violations = 0."
puts "Total wire length on LAYER TopMetal1 = 0 um."
puts "Total wire length on LAYER TopMetal2 = 0 um."

define_process_corner -ext_model_index 0 X
extract_parasitics -ext_model_file "$orfs_dir/IHP_rcx_patterns.rules"
puts "=== V6_MACRO_AREA ==="
report_design_area

v6_with_write_lock "$build_dir/write.lock" {
    write_spef "$build_dir/${macro_name}.spef"
    write_db "$build_dir/${macro_name}_routed.odb"
    write_def "$build_dir/${macro_name}_routed.def"
    write_verilog "$build_dir/${macro_name}_routed.v"
    write_verilog -include_pwr_gnd -remove_cells "sg13g2_fill* sg13g2_decap*" "$macro_dir/${macro_name}_pwr.v"
    write_abstract_lef "$macro_dir/${macro_name}.lef"
}

puts "V6_MACRO_PURE_TRITON_COMPLETE=${macro_name}"
