# =============================================================================
# rtl_v7_falcon/scripts/v7_38a_tcl_helpers.tcl
# Pure Tcl helper procedures for FALCON V7.0.1 / SYNC-38 Gate 38A (zero top-level side effects).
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
    set f1 [$db findMaster "sg13g2_fill_1"]
    set f2 [$db findMaster "sg13g2_fill_2"]
    set f4 [$db findMaster "sg13g2_fill_4"]
    set f8 [$db findMaster "sg13g2_fill_8"]
    if {$f1 eq "NULL" || $f2 eq "NULL" || $f4 eq "NULL" || $f8 eq "NULL"} {
        puts "V6_M1_DECAP_FILTER: fill masters missing, skipped"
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
                set cur_ln [expr {$lyr ne "NULL" ? [$lyr getName] : ""}]
                set hw [expr {$lyr ne "NULL" ? [$lyr getWidth] / 2 : 100}]
                set jpt($jid) [list $px $py]; set jln($jid) $cur_ln; set jhw($jid) $hw
            } elseif {$op == 8} {
                if {$cur_ln eq "Metal1"} {
                    for {set b [expr {($py - 200) / 3780}]} {$b <= [expr {($py + 200) / 3780}]} {incr b} {
                        lappend m1_band($b) [list [expr {$px - 200}] [expr {$py - 200}] [expr {$px + 200}] [expr {$py + 200}]]
                    }
                }
                set jpt($jid) [list $px $py]; set jln($jid) $cur_ln; set jhw($jid) $hw
            }
        }
    }
    set swapped 0
    foreach inst [$block getInsts] {
        set mn [[$inst getMaster] getName]
        if {$mn ne "sg13g2_decap_4" && $mn ne "sg13g2_decap_8"} { continue }
        set ibb [$inst getBBox]
        set ix1 [expr {[$ibb xMin] - 250}]
        set iy1 [expr {[$ibb yMin] - 250}]
        set ix2 [expr {[$ibb xMax] + 250}]
        set iy2 [expr {[$ibb yMax] + 250}]
        set b [expr {[$ibb yMin] / 3780}]
        if {![info exists m1_band($b)]} { continue }
        set hit 0
        foreach seg $m1_band($b) {
            lassign $seg sx1 sy1 sx2 sy2
            if {$sx1 <= $ix2 && $sx2 >= $ix1 && $sy1 <= $iy2 && $sy2 >= $iy1} {
                set hit 1
                break
            }
        }
        if {$hit} {
            if {$mn eq "sg13g2_decap_8"} {
                set iloc [$inst getLocation]
                set ix0 [lindex $iloc 0]
                set iy0 [lindex $iloc 1]
                set iori [$inst getOrient]
                set iname [$inst getName]
                $inst swapMaster $f4
                set c2 [odb::dbInst_create $block $f2 "${iname}_f2"]
                $c2 setOrient $iori
                $c2 setLocation [expr {$ix0 + 1920}] $iy0
                $c2 setPlacementStatus FIRM
                set c1 [odb::dbInst_create $block $f1 "${iname}_f1"]
                $c1 setOrient $iori
                $c1 setLocation [expr {$ix0 + 2880}] $iy0
                $c1 setPlacementStatus FIRM
            } else {
                $inst swapMaster $f4
            }
            incr swapped
        }
    }
    puts "V6_M1_DECAP_FILTER: swapped=$swapped"
    return $swapped
}

proc v6_wire_to_obstructions {block w obs_var rect_cnt_var} {
    upvar 1 $obs_var obs_list
    upvar 1 $rect_cnt_var rect_obs_cnt
    set dec [odb::dbWireDecoder]
    $dec begin $w
    set cur_lyr "NULL"
    set hw 100
    set has_pt 0
    set px 0
    set py 0
    unset -nocomplain jpt
    unset -nocomplain jlyr
    unset -nocomplain jhw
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
            set pt [$dec getPoint]
            set x [lindex $pt 0]
            set y [lindex $pt 1]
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

proc v7_gate_a_bin_density_check {block {max_bin_pct 85.0}} {
    set dbu [$block getDbUnitsPerMicron]
    set bin_dbu [expr {100 * $dbu}]
    set core [$block getCoreArea]
    set cx0 [$core xMin]
    set cy0 [$core yMin]
    unset -nocomplain row_area
    unset -nocomplain cell_area
    set tot_row_um2 0.0
    set tot_cell_um2 0.0
    set dbu2 [expr {double($dbu) * double($dbu)}]

    foreach row [$block getRows] {
        set rbb [$row getBBox]
        set rx1 [$rbb xMin]
        set ry1 [$rbb yMin]
        set rx2 [$rbb xMax]
        set ry2 [$rbb yMax]
        if {$rx2 <= $rx1 || $ry2 <= $ry1} { continue }
        set bx1 [expr {($rx1 - $cx0) / $bin_dbu}]
        set bx2 [expr {($rx2 - 1 - $cx0) / $bin_dbu}]
        set by1 [expr {($ry1 - $cy0) / $bin_dbu}]
        set by2 [expr {($ry2 - 1 - $cy0) / $bin_dbu}]
        for {set bx $bx1} {$bx <= $bx2} {incr bx} {
            set gx1 [expr {$cx0 + $bx * $bin_dbu}]
            set gx2 [expr {$gx1 + $bin_dbu}]
            set ox1 [expr {$rx1 > $gx1 ? $rx1 : $gx1}]
            set ox2 [expr {$rx2 < $gx2 ? $rx2 : $gx2}]
            if {$ox2 <= $ox1} { continue }
            for {set by $by1} {$by <= $by2} {incr by} {
                set gy1 [expr {$cy0 + $by * $bin_dbu}]
                set gy2 [expr {$gy1 + $bin_dbu}]
                set oy1 [expr {$ry1 > $gy1 ? $ry1 : $gy1}]
                set oy2 [expr {$ry2 < $gy2 ? $ry2 : $gy2}]
                if {$oy2 <= $oy1} { continue }
                set a_um2 [expr {double($ox2 - $ox1) * double($oy2 - $oy1) / $dbu2}]
                set key "${bx}_${by}"
                set row_area($key) [expr {[info exists row_area($key)] ? ($row_area($key) + $a_um2) : $a_um2}]
                set tot_row_um2 [expr {$tot_row_um2 + $a_um2}]
            }
        }
    }

    foreach inst [$block getInsts] {
        set mst [$inst getMaster]
        if {[$mst isBlock] || ![$inst isPlaced]} { continue }
        set mname [$mst getName]
        if {[string match "sg13g2_fill*" $mname] || [string match "sg13g2_decap*" $mname]} { continue }
        set ibb [$inst getBBox]
        set ix1 [$ibb xMin]
        set iy1 [$ibb yMin]
        set ix2 [$ibb xMax]
        set iy2 [$ibb yMax]
        if {$ix2 <= $ix1 || $iy2 <= $iy1} { continue }
        set bx1 [expr {($ix1 - $cx0) / $bin_dbu}]
        set bx2 [expr {($ix2 - 1 - $cx0) / $bin_dbu}]
        set by1 [expr {($iy1 - $cy0) / $bin_dbu}]
        set by2 [expr {($iy2 - 1 - $cy0) / $bin_dbu}]
        for {set bx $bx1} {$bx <= $bx2} {incr bx} {
            set gx1 [expr {$cx0 + $bx * $bin_dbu}]
            set gx2 [expr {$gx1 + $bin_dbu}]
            set ox1 [expr {$ix1 > $gx1 ? $ix1 : $gx1}]
            set ox2 [expr {$ix2 < $gx2 ? $ix2 : $gx2}]
            if {$ox2 <= $ox1} { continue }
            for {set by $by1} {$by <= $by2} {incr by} {
                set gy1 [expr {$cy0 + $by * $bin_dbu}]
                set gy2 [expr {$gy1 + $bin_dbu}]
                set oy1 [expr {$iy1 > $gy1 ? $iy1 : $gy1}]
                set oy2 [expr {$iy2 < $gy2 ? $iy2 : $gy2}]
                if {$oy2 <= $oy1} { continue }
                set a_um2 [expr {double($ox2 - $ox1) * double($oy2 - $oy1) / $dbu2}]
                set key "${bx}_${by}"
                set cell_area($key) [expr {[info exists cell_area($key)] ? ($cell_area($key) + $a_um2) : $a_um2}]
                set tot_cell_um2 [expr {$tot_cell_um2 + $a_um2}]
            }
        }
    }

    set raw_util [expr {$tot_row_um2 > 0.0 ? (100.0 * $tot_cell_um2 / $tot_row_um2) : 0.0}]
    set max_util 0.0
    set at_bin "0_0"
    set bins_over 0
    foreach key [lsort [array names cell_area]] {
        set ca $cell_area($key)
        set u [expr {100.0 * $ca / 10000.0}]
        if {$u > $max_util} {
            set max_util $u
            set at_bin $key
        }
        if {$u > $max_bin_pct} {
            incr bins_over
        }
    }

    puts [format "V7_GATE_A: raw_util=%.2f%% max_100um_bin=%.1f%% at_bin=%s bins_over_85=%d" $raw_util $max_util $at_bin $bins_over]
    if {$max_util > $max_bin_pct || $bins_over > 0} {
        error [format "V7_GATE_A_ABORT: raw_util=%.2f%% max_100um_bin=%.1f%% at_bin=%s bins_over_85=%d (limit=%.1f%%)" $raw_util $max_util $at_bin $bins_over $max_bin_pct]
    }
}
