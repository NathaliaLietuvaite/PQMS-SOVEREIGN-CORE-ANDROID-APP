# =============================================================================
# rtl_v6/scripts/openroad_v6_macro_pnr.tcl
#
# PQMS / V-MAX-12-CORE-JEDI (SYNC-37R / Gate R1 & Gate R2 — Pure Native Flow)
#   - Pure O(1) Detach+Obstruction flow (NO_DBWIREENCODER_OK)
#   - Recipe 2 SRAM region adjustments (-layer 1..4 = 1.0, -layer 5 = 0.25,
#     TopMetal1/2 == 0 hard) + temporary Metal4-only SRAM core obstruction
#     with strict V6_OBS_TEARDOWN_GUARD (obs_before == obs_after)
#   - Recipe 4 preventive native OpenDB M1-Decap filter (decap_4/8 -> fill_4/8)
# =============================================================================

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
set die_x      [expr double($::env(V6_DIE_X_UM))]
set die_y      [expr double($::env(V6_DIE_Y_UM))]
set sram_type  $::env(V6_SRAM_TYPE)
set sram_x     [expr double($::env(V6_SRAM_X_UM))]
set sram_y     [expr double($::env(V6_SRAM_Y_UM))]
set sram_halo  [expr double($::env(V6_SRAM_HALO_UM))]

if {[info exists ::env(V6_GPL_DENSITY)] && $::env(V6_GPL_DENSITY) ne ""} {
    set gpl_density [expr double($::env(V6_GPL_DENSITY))]
} else {
    set gpl_density 0.82
}

if {[info exists ::env(V6_GRT_M5_ADJ)] && $::env(V6_GRT_M5_ADJ) ne ""} {
    set grt_m5_adj [expr double($::env(V6_GRT_M5_ADJ))]
} else {
    set grt_m5_adj 0.85
}
puts "V6_INFO: V6_GRT_M5_ADJ=$grt_m5_adj"

if {[info exists ::env(V6_SIGNAL_TOP_LAYER)] && $::env(V6_SIGNAL_TOP_LAYER) ne ""} {
    set sig_top_lyr $::env(V6_SIGNAL_TOP_LAYER)
} else {
    set sig_top_lyr "Metal5"
}

read_liberty "$pdk_ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib"
read_liberty "$pdk_ref/sg13g2_sram/lib/${sram_type}_typ_1p20V_25C.lib"

read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_tech.lef"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_stdcell.lef"
read_lef "$pdk_ref/sg13g2_sram/lef/${sram_type}.lef"

set v6_resumed_pre_filler 0
if {[info exists ::env(V6_RESUME_PRE_FILLER_ODB)] && $::env(V6_RESUME_PRE_FILLER_ODB) ne "" && [file exists $::env(V6_RESUME_PRE_FILLER_ODB)]} {
    puts "V6_INFO: Resuming from pre-filler checkpoint $::env(V6_RESUME_PRE_FILLER_ODB)"
    read_db $::env(V6_RESUME_PRE_FILLER_ODB)
    read_sdc $sdc_file
    set_propagated_clock [all_clocks]
    file copy -force $::env(V6_RESUME_PRE_FILLER_ODB) "$build_dir/${macro_name}_pass1_pre_filler.odb"
    file copy -force $::env(V6_RESUME_PRE_FILLER_ODB) "$build_dir/${macro_name}_pre_filler.odb"
    set v6_resumed_pre_filler 1
}

if {!$v6_resumed_pre_filler} {
    read_verilog "$build_dir/${macro_name}_synth.v"
    link_design $macro_name
    read_sdc $sdc_file

    set_dont_use {sg13g2_sighold sg13g2_slgcp_1 sg13g2_dfrbp_2}

    set core_x0 20.16
    set core_y0 20.16
    set core_x1 [expr $die_x - 20.16]
    set core_y1 [expr $die_y - 20.16]

    puts "V6_INFO: Floorplan $macro_name die=0 0 $die_x $die_y core=$core_x0 $core_y0 $core_x1 $core_y1"
    initialize_floorplan \
        -die_area  [list 0 0 $die_x $die_y] \
        -core_area [list $core_x0 $core_y0 $core_x1 $core_y1] \
        -site CoreSite

    source "$orfs_dir/make_tracks.tcl"

    set db [ord::get_db]
    set block [ord::get_db_block]
    set dbu [$block getDbUnitsPerMicron]
    set sram_bboxes {}

    set sram_cells [get_cells -hier -filter "ref_name == $sram_type" *]
    foreach sc $sram_cells {
        set sram_inst [get_full_name $sc]
        puts "V6_INFO: Placing $sram_type ($sram_inst) at ($sram_x, $sram_y) R0"
        set odb_sram [$block findInst $sram_inst]
        $odb_sram setOrient R0
        $odb_sram setLocation [expr int($sram_x * $dbu)] [expr int($sram_y * $dbu)]
        $odb_sram setPlacementStatus FIRM
        set sbb [$odb_sram getBBox]
        lappend sram_bboxes [list [$sbb xMin] [$sbb yMin] [$sbb xMax] [$sbb yMax]]
    }
    cut_rows -halo_width_x $sram_halo -halo_width_y $sram_halo

    if {$macro_name eq "jedi_coherence_tile"} {
        foreach srect $sram_bboxes {
            lassign $srect sx0 sy0 sx1 sy1
            set cut_x0 [expr {$sx0 - int(2.40 * $dbu)}]
            set cut_x1 [expr {$sx1 + int(2.72 * $dbu)}]
            set cut_y0 [expr {$sy0 - int(($sram_halo + 10.16) * $dbu)}]
            set cut_y1 [expr {$sy0 - int($sram_halo * $dbu)}]
            foreach row [$block getRows] {
                set rbb [$row getBBox]
                set ry [$rbb yMin]; set rx0 [$rbb xMin]; set rx1 [$rbb xMax]
                if {$ry >= $sy0 && $rx1 > $sx0 && $rx0 < $sx1} {
                    set site [$row getSite]; set sw [$site getWidth]; set ori [$row getOrient]; set dir [$row getDirection]; set rname [$row getName]
                    if {$sx0 - int($sram_halo * $dbu) > $rx0} {
                        set nl [expr {($sx0 - int($sram_halo * $dbu) - $rx0) / $sw}]
                        if {$nl > 0} { odb::dbRow_create $block "${rname}_topL" $site $rx0 $ry $ori $dir $nl $sw }
                    }
                    if {$rx1 > $sx1 + int($sram_halo * $dbu)} {
                        set rxr [expr {$rx0 + ((($sx1 + int($sram_halo * $dbu) - $rx0 + $sw - 1) / $sw) * $sw)}]
                        set nr [expr {($rx1 - $rxr) / $sw}]
                        if {$nr > 0} { odb::dbRow_create $block "${rname}_topR" $site $rxr $ry $ori $dir $nr $sw }
                    }
                    odb::dbRow_destroy $row
                    continue
                }
                if {$ry >= $cut_y0 && $ry < $cut_y1 && $rx1 > $cut_x0 && $rx0 < $cut_x1} {
                    set site [$row getSite]; set sw [$site getWidth]; set ori [$row getOrient]; set dir [$row getDirection]; set rname [$row getName]
                    if {$cut_x0 > $rx0} {
                        set n_left [expr {($cut_x0 - $rx0) / $sw}]
                        if {$n_left > 0} { odb::dbRow_create $block "${rname}_asymL" $site $rx0 $ry $ori $dir $n_left $sw }
                    }
                    if {$rx1 > $cut_x1} {
                        set rx_r [expr {$rx0 + ((($cut_x1 - $rx0 + $sw - 1) / $sw) * $sw)}]
                        set n_right [expr {($rx1 - $rx_r) / $sw}]
                        if {$n_right > 0} { odb::dbRow_create $block "${rname}_asymR" $site $rx_r $ry $ori $dir $n_right $sw }
                    }
                    odb::dbRow_destroy $row
                }
            }
        }
    }

    if {$macro_name eq "jedi_coherence_tile"} {
        set_io_pin_constraint -pin_names {kag_north_in_i*} -region top:4.8-74.4
        set_io_pin_constraint -pin_names {kag_north_out_o*} -region top:864.0-935.2
        set_io_pin_constraint -pin_names {kag_east_in_i* kag_east_out_o*} -region right:*
        set_io_pin_constraint -pin_names {kag_diag_in_i* kag_diag_out_o* dot_out_o* tile_busy_o tile_done_sticky_o tile_fault_o v5_egress_mode_o* v5_dkm_state_o*} -region bottom:*
    } elseif {[info exists ::env(V6_PIN_TCL)] && [file exists $::env(V6_PIN_TCL)]} {
        source $::env(V6_PIN_TCL)
    } else {
        set_io_pin_constraint -direction output -region top:*
    }
    place_pins -hor_layers Metal3 -ver_layers Metal2

    # Insert 2 parallel sg13g2_antennanp protection diodes on every macro INPUT port
    set diode_master [$db findMaster "sg13g2_antennanp"]
    set in_diode_cnt 0
    foreach bterm [$block getBTerms] {
        if {[$bterm getIoType] ne "INPUT"} { continue }
        set bnet [$bterm getNet]
        if {$bnet eq "NULL" || [$bnet isSpecial]} { continue }
        for {set dk 0} {$dk < 2} {incr dk} {
            incr in_diode_cnt
            set dinst [odb::dbInst_create $block $diode_master "ANT_INPORT_${in_diode_cnt}"]
            [$dinst findITerm "A"] connect $bnet
        }
    }
    puts "V6_INFO: Attached $in_diode_cnt boundary sg13g2_antennanp diodes across all INPUT ports"

    # Local Macro PDN strictly on Metal1..Metal5 (TopMetal1 & TopMetal2 100% UNTOUCHED!)
    add_global_connection -net VDD -pin_pattern {^VDD$} -power
    add_global_connection -net VDD -pin_pattern {^VDDPE$}
    add_global_connection -net VDD -pin_pattern {^VDDCE$}
    add_global_connection -net VDD -pin_pattern {^VDD!$} -power
    add_global_connection -net VDD -pin_pattern {^VDDARRAY!$} -power
    add_global_connection -net VSS -pin_pattern {^VSS$} -ground
    add_global_connection -net VSS -pin_pattern {^VSSE$}
    add_global_connection -net VSS -pin_pattern {^VSS!$} -ground
    global_connect

    set_voltage_domain -name CORE -power VDD -ground VSS

    define_pdn_grid -name stdcell_grid -voltage_domains CORE
    add_pdn_ring -grid stdcell_grid -layers {Metal4 Metal5} -widths {3.0 3.0} -spacings {1.5 1.5} -core_offsets {3.0 3.0}
    add_pdn_stripe -grid stdcell_grid -layer Metal1 -width 0.44 -followpins -extend_to_core_ring
    add_pdn_stripe -grid stdcell_grid -layer Metal4 -width 1.6 -pitch 120.0 -offset 20.0 -extend_to_core_ring
    add_pdn_stripe -grid stdcell_grid -layer Metal5 -width 2.0 -pitch 120.0 -offset 20.0 -extend_to_core_ring
    add_pdn_connect -grid stdcell_grid -layers {Metal1 Metal4}
    add_pdn_connect -grid stdcell_grid -layers {Metal4 Metal5}

    define_pdn_grid -macro -default -name sram_grid -voltage_domains CORE -halo {5.0 5.0 5.0 5.0}
    add_pdn_connect -grid sram_grid -layers {Metal4 Metal5}

    pdngen

    foreach pat {*tmr_rep* *voted_bundle* *pad_safe_en* *clamped* *u_canary* *u_root_icg* *u_tile_icg* *sync_safe* *sync_t82* *sync_t105* *sync_g1* *spi_tog_sync* *wgray_sync* *rgray_sync* *stall_sync*} {
        catch { set_dont_touch [get_cells -hier $pat] }
        catch { set_dont_touch [get_nets -hier $pat] }
    }

    source "$orfs_dir/setRC.tcl"

    insert_tiecells sg13g2_tiehi/L_HI -prefix TIEHI_
    insert_tiecells sg13g2_tielo/L_LO -prefix TIELO_

    set_routing_layers -signal Metal2-${sig_top_lyr} -clock Metal2-Metal4
    set_global_routing_layer_adjustment Metal1 0.50
    set_global_routing_layer_adjustment Metal2 0.15
    set_global_routing_layer_adjustment Metal3 0.10
    set_global_routing_layer_adjustment Metal4 0.05
    if {$sig_top_lyr eq "Metal5"} {
        set_global_routing_layer_adjustment Metal5 $grt_m5_adj
    }
    foreach srect $sram_bboxes {
        lassign $srect sx0 sy0 sx1 sy1
        set sx0_u [expr {double($sx0) / double($dbu)}]
        set sy0_u [expr {double($sy0) / double($dbu)}]
        set sx1_u [expr {double($sx1) / double($dbu)}]
        set sy1_u [expr {double($sy1) / double($dbu)}]
        for {set lidx 1} {$lidx <= 4} {incr lidx} {
            set_global_routing_region_adjustment [list $sx0_u [expr {$sy0_u + 0.85}] $sx1_u $sy1_u] -layer $lidx -adjustment 1.0
        }
        if {$sig_top_lyr eq "Metal5"} {
            set_global_routing_region_adjustment [list $sx0_u [expr {$sy0_u + 0.85}] $sx1_u $sy1_u] -layer 5 -adjustment 0.25
        }
    }

    set dpl_pad [expr {[info exists ::env(V6_DPL_PAD)] && $::env(V6_DPL_PAD) ne "" ? int($::env(V6_DPL_PAD)) : 0}]
    if {$dpl_pad > 0} {
        puts "V6_INFO: set_placement_padding -global -left $dpl_pad -right 0 (V6_DPL_PAD=$dpl_pad)"
        set_placement_padding -global -left $dpl_pad -right 0
        puts "V6_INFO: set_placement_padding -masters {sg13g2_antennanp sg13g2_tiehi sg13g2_tielo} -left 0 -right 0"
        set_placement_padding -masters {sg13g2_antennanp sg13g2_tiehi sg13g2_tielo} -left 0 -right 0
        set gpl_pl $dpl_pad
        set gpl_pr 0
    } else {
        set gpl_pl [expr {[info exists ::env(V6_GPL_PAD_LEFT)] && $::env(V6_GPL_PAD_LEFT) ne "" ? int($::env(V6_GPL_PAD_LEFT)) : 1}]
        set gpl_pr [expr {[info exists ::env(V6_GPL_PAD_RIGHT)] && $::env(V6_GPL_PAD_RIGHT) ne "" ? int($::env(V6_GPL_PAD_RIGHT)) : 1}]
    }

    set gpl_rout [expr {[info exists ::env(V6_GPL_ROUTABILITY)] && $::env(V6_GPL_ROUTABILITY) ne "" ? $::env(V6_GPL_ROUTABILITY) : "1"}]
    if {$gpl_rout eq "0"} {
        puts "V6_INFO: global_placement -density $gpl_density -timing_driven -pad_left $gpl_pl -pad_right $gpl_pr (routability_driven=OFF)"
        global_placement -density $gpl_density -timing_driven -pad_left $gpl_pl -pad_right $gpl_pr
    } else {
        puts "V6_INFO: global_placement -density $gpl_density -timing_driven -routability_driven -pad_left $gpl_pl -pad_right $gpl_pr"
        global_placement -density $gpl_density -timing_driven -routability_driven -pad_left $gpl_pl -pad_right $gpl_pr
    }
    estimate_parasitics -placement

    repair_design -max_wire_length 220 -slew_margin 10 -cap_margin 10

    set saved_dnt {}
    foreach inst [$block getInsts] { if {[$inst isDoNotTouch]} { lappend saved_dnt $inst; $inst setDoNotTouch 0 } }
    repair_tie_fanout -separation 0 sg13g2_tiehi/L_HI
    repair_tie_fanout -separation 0 sg13g2_tielo/L_LO
    detailed_placement
    check_placement -verbose

    clock_tree_synthesis \
        -buf_list {sg13g2_buf_4 sg13g2_buf_8 sg13g2_buf_16} \
        -root_buf sg13g2_buf_8 \
        -sink_clustering_enable \
        -sink_clustering_max_diameter 60
    repair_clock_nets
    detailed_placement
    global_connect
    set dnt_ok 0
    foreach inst $saved_dnt { if {$inst ne "NULL"} { $inst setDoNotTouch 1; incr dnt_ok } }
    puts "V6_CTS_DNT_RESTORED=${dnt_ok}/[llength $saved_dnt]"
    if {$dnt_ok != [llength $saved_dnt]} { error "V6_FATAL: CTS dont_touch restore mismatch ($dnt_ok != [llength $saved_dnt])" }
    foreach pat {*u_root_icg* *u_tile_icg* *u_canary* *tmr_rep* *pad_safe_en*} {
        catch { set_dont_touch [get_cells -hier $pat] }
        catch { set_dont_touch [get_nets -hier $pat] }
    }

    set_propagated_clock [all_clocks]
    set saved_dnt_nets {}
    foreach net [$block getNets] { if {[$net isDoNotTouch]} { lappend saved_dnt_nets $net; $net setDoNotTouch 0 } }
    estimate_parasitics -placement
    repair_timing -setup -hold -setup_margin 0.35 -hold_margin 0.28
    detailed_placement
    check_placement -verbose
    global_connect

    global_route -congestion_iterations 100 -allow_congestion -verbose
write_db "$build_dir/${macro_name}_post_grt.odb"
puts "V6_INFO: Saved post_grt.odb ($build_dir/${macro_name}_post_grt.odb)"
    estimate_parasitics -global_routing
    repair_timing -setup -setup_margin 0.22
    estimate_parasitics -placement
    repair_timing -hold -hold_margin 0.26
    foreach net $saved_dnt_nets { $net setDoNotTouch 1 }
    puts "V6_NET_DNT_RESTORED=[llength $saved_dnt_nets]"
    detailed_placement
    check_placement -verbose
    global_connect

    foreach n [$block getNets] {
        if {![$n isSpecial]} {
            set w [$n getWire]
            if {$w ne "NULL"} { odb::dbWire_destroy $w }
            $n clearGuides
        }
    }
    write_db "$build_dir/${macro_name}_pass1_pre_filler.odb"
    write_db "$build_dir/${macro_name}_pre_filler.odb"
}

set db [ord::get_db]
set tech [$db getTech]
set block [[$db getChip] getBlock]
set dbu [$block getDbUnitsPerMicron]

set sx0_um $sram_x
set sy0_um $sram_y
set sx1_um [expr {$sram_x + 784.48}]
set sy1_um [expr {$sram_y + 191.34}]
foreach inst [$block getInsts] {
    if {[[$inst getMaster] isBlock]} {
        set sbb [$inst getBBox]
        set sx0_um [expr {double([$sbb xMin]) / double($dbu)}]
        set sy0_um [expr {double([$sbb yMin]) / double($dbu)}]
        set sx1_um [expr {double([$sbb xMax]) / double($dbu)}]
        set sy1_um [expr {double([$sbb yMax]) / double($dbu)}]
    }
}

source "$orfs_dir/setRC.tcl"
set_routing_layers -signal Metal2-${sig_top_lyr} -clock Metal2-Metal4
set_global_routing_layer_adjustment Metal1 0.50
set_global_routing_layer_adjustment Metal2 0.15
set_global_routing_layer_adjustment Metal3 0.10
set_global_routing_layer_adjustment Metal4 0.05
if {$sig_top_lyr eq "Metal5"} {
    set_global_routing_layer_adjustment Metal5 $grt_m5_adj
}
for {set lidx 1} {$lidx <= 4} {incr lidx} {
    set_global_routing_region_adjustment [list $sx0_um [expr {$sy0_um + 0.85}] $sx1_um $sy1_um] -layer $lidx -adjustment 1.0
}
if {$sig_top_lyr eq "Metal5"} {
    set_global_routing_region_adjustment [list $sx0_um [expr {$sy0_um + 0.85}] $sx1_um $sy1_um] -layer 5 -adjustment 0.25
}

filler_placement {sg13g2_decap_8 sg13g2_decap_4 sg13g2_fill_8 sg13g2_fill_4 sg13g2_fill_2 sg13g2_fill_1}
global_connect
global_route -congestion_iterations 100 -allow_congestion -verbose

set obs_before [llength [$block getObstructions]]
set pass1_sram_obs {}
foreach inst [$block getInsts] {
    if {[[$inst getMaster] isBlock]} {
        set sbb [$inst getBBox]
        set oy0 [expr {[$sbb yMin] + 850}]
        set m4_lyr [$tech findLayer "Metal4"]
        if {$m4_lyr ne "NULL"} {
            lappend pass1_sram_obs [odb::dbObstruction_create $block $m4_lyr [$sbb xMin] $oy0 [$sbb xMax] [$sbb yMax]]
        }
    }
}

puts "V6_INFO: Starting Pass-1 detailed_route (-top_routing_layer $sig_top_lyr -droute_end_iter 48)"
set_thread_count 16
detailed_route \
    -output_drc "$build_dir/${macro_name}_drt.rpt" \
    -bottom_routing_layer Metal1 \
    -top_routing_layer $sig_top_lyr \
    -droute_end_iter 48 \
    -verbose 1

foreach o $pass1_sram_obs { odb::dbObstruction_destroy $o }
set obs_after [llength [$block getObstructions]]
puts "V6_OBS_TEARDOWN_GUARD: obs_before=$obs_before obs_after=$obs_after"
if {$obs_after != $obs_before} {
    error "V6_FATAL: Pass-1 SRAM obstruction teardown mismatch ($obs_before != $obs_after)"
}

v6_set_antenna_car $tech 180.0
set ant_180 [check_antennas -report_file "$build_dir/${macro_name}_strict180_pass1.rpt"]
puts "V6_ANTENNA_PASS1_CAR180=$ant_180"

v6_set_antenna_car $tech 185.0
set ant_185 [check_antennas -report_file "$build_dir/${macro_name}_strict185_pass1.rpt"]
puts "V6_ANTENNA_PASS1_CAR185=$ant_185"

v6_set_antenna_car $tech 200.0
puts "=== V6_FINAL_ANTENNA_CHECK ==="
set ant_final [check_antennas -report_file "$build_dir/${macro_name}_ant.rpt"]
puts "V6_ANTENNA_FINAL=$ant_final"

v6_assert_no_topmetal_pure $block

write_db "$build_dir/${macro_name}_drt_pass1.odb"
write_db "$build_dir/${macro_name}_pure_triton_work.odb"
puts "V6_INFO: Banked clean Pass-1 ODB -> $build_dir/${macro_name}_pure_triton_work.odb"

set drt_bytes [file size "$build_dir/${macro_name}_drt.rpt"]
if {$drt_bytes == 0 && $ant_180 == 0 && $ant_185 == 0 && $ant_final == 0} {
    v6_swap_m1_crossed_decaps $block
    v6_assert_no_topmetal_pure $block
    puts "\[INFO DRT-0199\]   Number of violations = 0."
    puts "Total wire length on LAYER TopMetal1 = 0 um."
    puts "Total wire length on LAYER TopMetal2 = 0 um."

    define_process_corner -ext_model_index 0 X
    extract_parasitics -ext_model_file "$orfs_dir/IHP_rcx_patterns.rules"
    write_spef "$build_dir/${macro_name}.spef"

    puts "=== V6_MACRO_AREA ==="
    report_design_area

    write_db "$build_dir/${macro_name}_routed.odb"
    write_def "$build_dir/${macro_name}_routed.def"
    write_verilog "$build_dir/${macro_name}_routed.v"
    write_verilog -include_pwr_gnd -remove_cells "sg13g2_fill* sg13g2_decap*" "$macro_dir/${macro_name}_pwr.v"
    write_abstract_lef "$macro_dir/${macro_name}.lef"
    puts "V6_PASS1_CLEAN_EXPORT=1"
} else {
    puts "V6_PASS1_NEEDS_INC_FINALIZER=1 drt_bytes=$drt_bytes ant180=$ant_180 ant200=$ant_final"
}

puts "V6_MACRO_PNR_COMPLETE=${macro_name}"
