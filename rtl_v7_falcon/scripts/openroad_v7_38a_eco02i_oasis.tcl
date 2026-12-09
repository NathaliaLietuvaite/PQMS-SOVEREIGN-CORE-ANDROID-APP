# =============================================================================
# rtl_v7_falcon/scripts/openroad_v7_38a_eco02i_oasis.tcl
# Zero-Shift 1:1 sg13g2_fill_8 -> sg13g2_buf_4 (3.84 um = 8 sites) Oasis ECO
# on _079706_/X (0.2479 pF / 2.058 ns TYP / 3.177 ns SLOW slew bottleneck).
# ZERO remove_fillers, ZERO detailed_placement, u_canary (9.2853 ns) & FAST hold UNTOUCHED!
# =============================================================================

source "/home/nathalia/vmax_workspace/repos/PQMS-SOVEREIGN-CORE-ANDROID-APP/rtl_v7_falcon/scripts/v7_38a_tcl_helpers.tcl"

proc v7_net_intersects_boxes {net box_list} {
    set w [$net getWire]
    if {$w eq "NULL"} { return 0 }
    set dec [odb::dbWireDecoder]
    $dec begin $w
    set px 0; set py 0; set hp 0
    unset -nocomplain jpt
    while {1} {
        set op [$dec next]
        if {$op == 12} { break }
        set jid [$dec getJunctionId]
        if {$op == 0} {
            set hp 0
        } elseif {$op == 1 || $op == 2 || $op == 3} {
            set jv [$dec getJunctionValue]
            if {[info exists jpt($jv)]} { lassign $jpt($jv) px py; set hp 1 } else { set hp 0 }
        } elseif {$op == 4 || $op == 5} {
            set pt [$dec getPoint]; set x [lindex $pt 0]; set y [lindex $pt 1]
            if {$hp} {
                set x1 [expr {$x < $px ? $x : $px}]; set x2 [expr {$x > $px ? $x : $px}]
                set y1 [expr {$y < $py ? $y : $py}]; set y2 [expr {$y > $py ? $y : $py}]
                foreach b $box_list {
                    lassign $b bx1 by1 bx2 by2
                    if {$x1 <= $bx2 && $x2 >= $bx1 && $y1 <= $by2 && $y2 >= $by1} {
                        return 1
                    }
                }
            }
            set jpt($jid) [list $x $y]; set px $x; set py $y; set hp 1
        } elseif {$op == 6 || $op == 7} {
            set jpt($jid) [list $px $py]
        }
    }
    return 0
}

set pdk_ref    $::env(IHP_PDK_REF)
set orfs_dir   $::env(ORFS_SG13G2_DIR)
set build_dir  $::env(V7_BUILD_DIR)
set sdc_file   $::env(V7_SDC_FILE)
set in_odb     $::env(V7_ECO_IN_ODB)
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

array set dirty_nets {}

set fill_inst [$block findInst "FILLER_0_121_3040"]
set drv_inst  [$block findInst "_079706_"]
set buf4      [$db findMaster "sg13g2_buf_4"]
if {$fill_inst eq "NULL" || $drv_inst eq "NULL" || $buf4 eq "NULL"} {
    error "V7_FATAL: Missing FILLER_0_121_3040, _079706_, or sg13g2_buf_4"
}
if {[[$fill_inst getMaster] getName] ne "sg13g2_fill_8"} {
    error "V7_FATAL: FILLER_0_121_3040 is not sg13g2_fill_8"
}

set floc [$fill_inst getLocation]
set fx [lindex $floc 0]; set fy [lindex $floc 1]
set fori [$fill_inst getOrient]
set fbb [$fill_inst getBBox]
set fx1 [$fbb xMin]; set fy1 [$fbb yMin]; set fx2 [$fbb xMax]; set fy2 [$fbb yMax]
set dbb [$drv_inst getBBox]
set dx1 [$dbb xMin]; set dy1 [$dbb yMin]; set dx2 [$dbb xMax]; set dy2 [$dbb yMax]

odb::dbInst_destroy $fill_inst
set b_inst [odb::dbInst_create $block $buf4 "eco02i_buf4_079706"]
$b_inst setOrient $fori
$b_inst setLocation $fx1 $fy1
$b_inst setPlacementStatus FIRM
set nbb [$b_inst getBBox]
if {[$nbb xMin] != $fx1 || [$nbb yMin] != $fy1 || [$nbb xMax] != $fx2 || [$nbb yMax] != $fy2} {
    error "V7_FATAL: BBox mismatch after setLocation ([$nbb xMin],[$nbb yMin],[$nbb xMax],[$nbb yMax]) != ($fx1,$fy1,$fx2,$fy2)"
}
global_connect

set x_iterm [$drv_inst findITerm "X"]
set old_net [$x_iterm getNet]
set new_net [odb::dbNet_create $block "eco02i_079706_in"]
$x_iterm disconnect
$x_iterm connect $new_net
[$b_inst findITerm "A"] connect $new_net
[$b_inst findITerm "X"] connect $old_net

set dirty_nets([$old_net getName]) 1
set dirty_nets([$new_net getName]) 1

# Also rip up non-protected neighbor signal nets within +-5um of the two pin sites
set cut_boxes [list \
    [list [expr {$fx1 - 5000}] [expr {$fy1 - 5000}] [expr {$fx2 + 5000}] [expr {$fy2 + 5000}]] \
    [list [expr {$dx1 - 4000}] [expr {$dy1 - 4000}] [expr {$dx2 + 4000}] [expr {$dy2 + 4000}]] \
]
foreach net [$block getNets] {
    if {[$net isSpecial] || [$net isDoNotTouch]} { continue }
    if {[$net getSigType] eq "CLOCK"} { continue }
    set nn [$net getName]
    if {[info exists dirty_nets($nn)]} { continue }
    if {[string match "*canary*" $nn] || [string match "*tmr_rep*" $nn] || [string match "*pad_safe*" $nn] || [string match "*sync*" $nn]} {
        continue
    }
    if {[v7_net_intersects_boxes $net $cut_boxes]} {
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
puts "V7_ECO02I_OASIS: Replaced FILLER_0_121_3040 (3.84um) 1:1 with eco02i_buf4_079706; dirty_nets=[array size dirty_nets]"

set sx0_um 1157.76; set sy0_um 194.0; set sx1_um 1942.24; set sy1_um 385.34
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
    -output_drc "$build_dir/${macro_name}_eco02i.drc" \
    -bottom_routing_layer Metal1 \
    -top_routing_layer Metal5 \
    -droute_end_iter 25 \
    -verbose 1

v6_teardown_obs_and_reattach $block $obs_before $temp_obs $detached_pairs
v6_assert_no_topmetal_pure $block

v6_with_write_lock "$build_dir/write.lock" {
    write_db "$build_dir/${macro_name}_eco02i_routed.odb"
}
puts "V7_38A_ECO02I_DONE=1"
exit 0
