source "/home/nathalia/vmax_workspace/repos/PQMS-SOVEREIGN-CORE-ANDROID-APP/rtl_v7_falcon/scripts/v7_38a_tcl_helpers.tcl"

set pdk_ref   $::env(IHP_PDK_REF)
set orfs_dir  $::env(ORFS_SG13G2_DIR)
set build_dir $::env(V7_BUILD_DIR)
set sdc_file  $::env(V7_SDC_FILE)
set in_odb    $::env(V7_IN_ODB)
set out_odb   $::env(V7_OUT_ODB)
set out_drc   $::env(V7_OUT_DRC)
set sram_type "RM_IHPSG13_1P_512x64_c2_bm_bist"

read_liberty "$pdk_ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib"
read_liberty "$pdk_ref/sg13g2_sram/lib/${sram_type}_typ_1p20V_25C.lib"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_tech.lef"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_stdcell.lef"
read_lef "$pdk_ref/sg13g2_sram/lef/${sram_type}.lef"

read_db $in_odb
read_sdc $sdc_file
set_propagated_clock [all_clocks]
source "$orfs_dir/setRC.tcl"

set db    [ord::get_db]
set tech  [$db getTech]
set block [[$db getChip] getBlock]
set dbu   [$block getDbUnitsPerMicron]
set die   [$block getDieArea]
set dx0   [$die xMin]
set dy0   [$die yMin]
set dx1   [$die xMax]
set dy1   [$die yMax]

proc clamp_int {v lo hi} {
    if {$v < $lo} { return $lo }
    if {$v > $hi} { return $hi }
    return $v
}

proc add_guide_box {net ly x1 y1 x2 y2 dx0 dy0 dx1 dy1} {
    set gx1 [clamp_int $x1 $dx0 $dx1]
    set gy1 [clamp_int $y1 $dy0 $dy1]
    set gx2 [clamp_int $x2 $dx0 $dx1]
    set gy2 [clamp_int $y2 $dy0 $dy1]
    if {$gx2 <= $gx1} { set gx2 [expr {$gx1 + 400}] }
    if {$gy2 <= $gy1} { set gy2 [expr {$gy1 + 400}] }
    set r [odb::new_Rect $gx1 $gy1 $gx2 $gy2]
    if {[catch {odb::dbGuide_create $net $ly $r}]} {
        if {[catch {odb::dbGuide_create $net $ly $r 0}]} {
            odb::dbGuide_create $net $ly $gx1 $gy1 $gx2 $gy2
        }
    }
}

proc synthesize_wire_guides {net tech pad dx0 dy0 dx1 dy1} {
    set w [$net getWire]
    if {$w eq "NULL"} { return 0 }
    set dec [odb::dbWireDecoder]
    $dec begin $w
    set px 0
    set py 0
    set has_pt 0
    set cur_ly ""
    set cnt 0
    unset -nocomplain jpt
    while {1} {
        set op [$dec next]
        if {$op == 12} { break }
        set jid [$dec getJunctionId]
        if {$op == 0} {
            set has_pt 0
            set cur_ly [[$dec getLayer] getName]
        } elseif {$op == 1 || $op == 2 || $op == 3} {
            set cur_ly [[$dec getLayer] getName]
            set jv [$dec getJunctionValue]
            if {[info exists jpt($jv)]} {
                lassign $jpt($jv) px py
                set has_pt 1
            } else {
                set has_pt 0
            }
        } elseif {$op == 4 || $op == 5} {
            set pt [$dec getPoint]
            set x [lindex $pt 0]
            set y [lindex $pt 1]
            if {$has_pt && $cur_ly ne ""} {
                set lo [$tech findLayer $cur_ly]
                set x1 [expr {($x < $px ? $x : $px) - $pad}]
                set x2 [expr {($x > $px ? $x : $px) + $pad}]
                set y1 [expr {($y < $py ? $y : $py) - $pad}]
                set y2 [expr {($y > $py ? $y : $py) + $pad}]
                add_guide_box $net $lo $x1 $y1 $x2 $y2 $dx0 $dy0 $dx1 $dy1
                incr cnt
            }
            set jpt($jid) [list $x $y]
            set px $x
            set py $y
            set has_pt 1
        } elseif {$op == 6 || $op == 7} {
            set jpt($jid) [list $px $py]
            set vobj [expr {$op == 6 ? [$dec getVia] : [$dec getTechVia]}]
            set bly [$vobj getBottomLayer]
            set tly [$vobj getTopLayer]
            if {$has_pt} {
                add_guide_box $net $bly [expr {$px - $pad}] [expr {$py - $pad}] [expr {$px + $pad}] [expr {$py + $pad}] $dx0 $dy0 $dx1 $dy1
                add_guide_box $net $tly [expr {$px - $pad}] [expr {$py - $pad}] [expr {$px + $pad}] [expr {$py + $pad}] $dx0 $dy0 $dx1 $dy1
                incr cnt 2
            }
            set bn [$bly getName]
            set tn [$tly getName]
            if {$cur_ly eq $bn} { set cur_ly $tn } elseif {$cur_ly eq $tn} { set cur_ly $bn }
        }
    }
    return $cnt
}

array set dirty_nets {_001438_ 1}
set sx1 [expr {int(1187.28 * $dbu)}]
set sy1 [expr {int(148.98 * $dbu)}]
set sx2 [expr {int(1199.28 * $dbu)}]
set sy2 [expr {int(160.98 * $dbu)}]

set net [$block findNet "_001438_"]
set added [synthesize_wire_guides $net $tech 1500 $dx0 $dy0 $dx1 $dy1]
foreach lname {Metal2 Metal3 Metal4 Metal5} {
    add_guide_box $net [$tech findLayer $lname] $sx1 $sy1 $sx2 $sy2 $dx0 $dy0 $dx1 $dy1
}
puts "V7_38A_ECO02U_FREEZE16217: net=_001438_ synth_added=$added guides_after=[llength [$net getGuides]]"

set obs_before [llength [$block getObstructions]]
v6_detach_and_obstruct_clean_nets $block dirty_nets temp_obs detached_pairs
foreach n [$block getNets] {
    if {![$n isSpecial] && ![info exists dirty_nets([$n getName])]} {
        $n clearGuides
    }
}

set_thread_count 16
detailed_route \
    -output_drc $out_drc \
    -bottom_routing_layer Metal1 \
    -top_routing_layer Metal5 \
    -droute_end_iter 25 \
    -verbose 1

v6_teardown_obs_and_reattach $block $obs_before $temp_obs $detached_pairs
v6_assert_no_topmetal_pure $block

v6_with_write_lock "$build_dir/write.lock" {
    write_db $out_odb
}
puts "V7_38A_PURIFY_PASS_DONE=1"
exit 0
