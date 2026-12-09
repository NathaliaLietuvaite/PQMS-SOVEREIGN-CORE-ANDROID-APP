# =============================================================================
# rtl_v7_falcon/scripts/openroad_v7_38a_spine_pnr.tcl
#
# PQMS / V-MAX-12 (FALCON V7.0.1 / SYNC-38 Gate 38A — Spine Mode B @ 100.0 MHz)
# Day-1 SG13G2-Hardened Pass-1 PnR Flow (3100.0 x 580.0 um, TopMetal1/2 == 0):
#   - V6-Gold-Spine placement parameters: gpl_dens=0.68, NO -routability_driven
#   - DPL padding: -global -left 1 -right 0, diode/tie masters -left 0 -right 0
#   - Configurable V7_MAX_WIRE_LEN (default 380) and V7_GATE_A_MAX_BIN (default 85.0)
#   - Gate A 100x100 um bin density Fail-Fast check right after pre_filler.odb
#   - Zero sg13g2_decap_8 in filler_placement -> 0 width-anomaly FEOL overlaps
#   - Temporary Metal4 SRAM core obstruction in DRT (-droute_end_iter 40)
#   - Exclusive {WRONLY CREAT EXCL} write.lock around final artifact flushes
# =============================================================================

source "/home/nathalia/vmax_workspace/repos/PQMS-SOVEREIGN-CORE-ANDROID-APP/rtl_v7_falcon/scripts/v7_38a_tcl_helpers.tcl"

set pdk_ref        $::env(IHP_PDK_REF)
set orfs_dir       $::env(ORFS_SG13G2_DIR)
set build_dir      $::env(V7_BUILD_DIR)
set macro_dir      $::env(V7_MACRO_DIR)
set macro_name     "jedi_central_spine"
set sdc_file       $::env(V7_SDC_FILE)
set pin_tcl        $::env(V7_PIN_TCL)

set die_x          3100.0
set die_y          580.0
set sram_type      "RM_IHPSG13_1P_512x64_c2_bm_bist"
set sram_x         1157.76
set sram_y         194.0
set sram_halo      25.0
set gpl_dens       [expr {[info exists ::env(V7_GPL_DENS)] ? double($::env(V7_GPL_DENS)) : 0.62}]
set max_wire_len   [expr {[info exists ::env(V7_MAX_WIRE_LEN)] ? int($::env(V7_MAX_WIRE_LEN)) : 380}]
set gate_a_max_bin [expr {[info exists ::env(V7_GATE_A_MAX_BIN)] ? double($::env(V7_GATE_A_MAX_BIN)) : 85.0}]

read_liberty "$pdk_ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib"
read_liberty "$pdk_ref/sg13g2_sram/lib/${sram_type}_typ_1p20V_25C.lib"

read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_tech.lef"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_stdcell.lef"
read_lef "$pdk_ref/sg13g2_sram/lef/${sram_type}.lef"

set pre_filler_odb "$build_dir/${macro_name}_pre_filler.odb"
if {[file exists $pre_filler_odb]} {
    puts "V7_38A_INFO: Resuming directly from verified $pre_filler_odb"
    read_db $pre_filler_odb
    read_sdc $sdc_file
    set_propagated_clock [all_clocks]
} else {
    read_verilog "$build_dir/${macro_name}_synth.v"
    link_design $macro_name
    read_sdc $sdc_file

    set_dont_use {sg13g2_sighold sg13g2_slgcp_1 sg13g2_dfrbp_2}

    set core_x0 20.16
    set core_y0 20.16
    set core_x1 [expr {$die_x - 20.16}]
    set core_y1 [expr {$die_y - 20.16}]

    puts "V7_38A_INFO: Floorplan $macro_name die=0 0 $die_x $die_y core=$core_x0 $core_y0 $core_x1 $core_y1 gpl_dens=$gpl_dens max_wire_len=$max_wire_len"
    initialize_floorplan \
        -die_area  [list 0 0 $die_x $die_y] \
        -core_area [list $core_x0 $core_y0 $core_x1 $core_y1] \
        -site CoreSite

    source "$orfs_dir/make_tracks.tcl"

    set db [ord::get_db]
    set block [ord::get_db_block]
    set dbu [$block getDbUnitsPerMicron]

    set sram_cells [get_cells -hier -filter "ref_name == $sram_type" *]
    foreach sc $sram_cells {
        set sram_inst [get_full_name $sc]
        puts "V7_38A_INFO: Placing $sram_type ($sram_inst) at ($sram_x, $sram_y) R0"
        set odb_sram [$block findInst $sram_inst]
        $odb_sram setOrient R0
        $odb_sram setLocation [expr {int($sram_x * $dbu)}] [expr {int($sram_y * $dbu)}]
        $odb_sram setPlacementStatus FIRM
    }
    cut_rows -halo_width_x $sram_halo -halo_width_y $sram_halo

    source $pin_tcl
    place_pins -hor_layers Metal3 -ver_layers Metal2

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
    puts "V7_38A_INFO: Attached $in_diode_cnt boundary sg13g2_antennanp diodes across INPUT ports"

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

    foreach pat {*tmr_rep* *pad_safe_en* *u_canary* *sync_safe* *wgray_sync* *rgray_sync*} {
        catch { set_dont_touch [get_cells -hier $pat] }
        catch { set_dont_touch [get_nets -hier $pat] }
    }

    source "$orfs_dir/setRC.tcl"
    insert_tiecells sg13g2_tiehi/L_HI -prefix TIEHI_
    insert_tiecells sg13g2_tielo/L_LO -prefix TIELO_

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

    set_placement_padding -global -left 1 -right 1
    set_placement_padding -masters {sg13g2_antennanp sg13g2_tiehi sg13g2_tielo} -left 0 -right 0
    global_placement -density $gpl_dens -timing_driven -pad_left 1 -pad_right 1
    estimate_parasitics -placement
    repair_design -max_wire_length $max_wire_len -slew_margin 10 -cap_margin 10
    repair_tie_fanout -separation 0 sg13g2_tiehi/L_HI
    repair_tie_fanout -separation 0 sg13g2_tielo/L_LO
    set_placement_padding -global -left 1 -right 0
    set_placement_padding -masters {sg13g2_antennanp sg13g2_tiehi sg13g2_tielo} -left 0 -right 0
    detailed_placement
    check_placement -verbose

    clock_tree_synthesis \
        -buf_list {sg13g2_buf_4 sg13g2_buf_8 sg13g2_buf_16} \
        -root_buf sg13g2_buf_8 \
        -sink_clustering_enable \
        -sink_clustering_max_diameter 60
    repair_clock_nets
    set_placement_padding -global -left 1 -right 0
    set_placement_padding -masters {sg13g2_antennanp sg13g2_tiehi sg13g2_tielo} -left 0 -right 0
    detailed_placement
    global_connect
    foreach pat {*u_root_icg*} {
        catch { set_dont_touch [get_cells -hier $pat] }
    }

    set_propagated_clock [all_clocks]
    estimate_parasitics -placement
    set_false_path -setup -through [get_nets *u_canary__canary_end_w*]
    repair_timing -setup -hold -setup_margin 1.50 -hold_margin 0.30
    set_placement_padding -global -left 1 -right 0
    set_placement_padding -masters {sg13g2_antennanp sg13g2_tiehi sg13g2_tielo} -left 0 -right 0
    detailed_placement
    check_placement -verbose
    global_connect

    global_route -congestion_iterations 100 -allow_congestion -verbose
    estimate_parasitics -global_routing
    repair_timing -setup -hold -setup_margin 1.42 -hold_margin 0.28
    set_placement_padding -global -left 1 -right 0
    set_placement_padding -masters {sg13g2_antennanp sg13g2_tiehi sg13g2_tielo} -left 0 -right 0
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
    v6_with_write_lock "$build_dir/write.lock" {
        write_db $pre_filler_odb
    }
}

set db [ord::get_db]
set tech [$db getTech]
set block [[$db getChip] getBlock]
set dbu [$block getDbUnitsPerMicron]

# Gate A: Pre-DRT 100x100 um Bin-Density Hotspot Fail-Fast Check (before filler_placement & DRT)
v7_gate_a_bin_density_check $block $gate_a_max_bin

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

# Day-1 SG13G2 decap_8 width-anomaly immunity: omit 7-site sg13g2_decap_8 completely!
filler_placement {sg13g2_decap_4 sg13g2_fill_8 sg13g2_fill_4 sg13g2_fill_2 sg13g2_fill_1}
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

puts "V7_38A_INFO: Starting Pass-1 detailed_route (-top_routing_layer Metal5 -droute_end_iter 40)"
set_thread_count 16
detailed_route \
    -output_drc "$build_dir/${macro_name}_pass1.drc" \
    -bottom_routing_layer Metal1 \
    -top_routing_layer Metal5 \
    -droute_end_iter 40 \
    -verbose 1

foreach o $pass1_sram_obs { odb::dbObstruction_destroy $o }
set obs_after [llength [$block getObstructions]]
puts "V6_OBS_TEARDOWN_GUARD: obs_before=$obs_before obs_after=$obs_after"
if {$obs_after != $obs_before} {
    error "V6_FATAL: Pass-1 SRAM obstruction teardown mismatch ($obs_before != $obs_after)"
}

v6_assert_no_topmetal_pure $block

v6_with_write_lock "$build_dir/write.lock" {
    write_db "$build_dir/${macro_name}_pass1_routed.odb"
}
puts "V7_38A_PASS1_DONE=1"
