# =============================================================================
# rtl_v7_falcon/scripts/openroad_v7_38a_eco02g.tcl
# Single-cell ECO 02g: 1x sg13g2_buf_8 on _079706_/X (2.058 ns slew bottleneck).
# u_canary (9.2853 ns) & FAST hold 100% UNTOUCHED!
# =============================================================================

source "/home/nathalia/vmax_workspace/repos/PQMS-SOVEREIGN-CORE-ANDROID-APP/rtl_v7_falcon/scripts/v7_38a_tcl_helpers.tcl"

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

remove_fillers
array set dirty_nets {}

set buf8 [$db findMaster "sg13g2_buf_8"]
set drv_inst [$block findInst "_079706_"]
if {$drv_inst ne "NULL" && $buf8 ne "NULL"} {
    set x_iterm [$drv_inst findITerm "X"]
    if {$x_iterm ne "NULL"} {
        set old_net [$x_iterm getNet]
        if {$old_net ne "NULL"} {
            set new_net [odb::dbNet_create $block "eco02g_079706_buf_in"]
            set b_inst [odb::dbInst_create $block $buf8 "eco02g_buf_079706_x"]
            set loc [$drv_inst getLocation]
            $b_inst setLocation [lindex $loc 0] [lindex $loc 1]
            $b_inst setOrient [$drv_inst getOrient]
            $b_inst setPlacementStatus PLACED
            $x_iterm disconnect
            $x_iterm connect $new_net
            [$b_inst findITerm "A"] connect $new_net
            [$b_inst findITerm "X"] connect $old_net
            set dirty_nets([$old_net getName]) 1
            set dirty_nets([$new_net getName]) 1
            puts "V7_ECO02G: Inserted 1x sg13g2_buf_8 eco02g_buf_079706_x on _079706_/X"
        }
    }
}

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
puts "V7_ECO02G_DIRTY_NETS: dirty_nets=[array size dirty_nets]"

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
    -output_drc "$build_dir/${macro_name}_eco02g.drc" \
    -bottom_routing_layer Metal1 \
    -top_routing_layer Metal5 \
    -droute_end_iter 20 \
    -verbose 1

v6_teardown_obs_and_reattach $block $obs_before $temp_obs $detached_pairs
v6_assert_no_topmetal_pure $block

v6_with_write_lock "$build_dir/write.lock" {
    write_db "$build_dir/${macro_name}_eco02g_routed.odb"
}
puts "V7_38A_ECO02G_DONE=1"
exit 0
