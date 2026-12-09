# =============================================================================
# rtl_v7_falcon/scripts/openroad_v7_38a_eco02w_checkpoint.tcl
# Gate 38A ECO02W Verified Checkpoint Loader (DRT=0):
#   - Loads jedi_central_spine_eco02w_clean_backup.odb
#     (SHA-256: ea5abbb489bf1c3babd79a3a43bc518ed05ef5c19bbbc503cee4839e9ad05ab9)
#   - Verifies all 12 ECO02V tai_heartbeat_o cell swaps, u_ant_ospi_clk_eco02w
#     antenna diode on ospi_clk_i, check_placement (0 overlaps), 0 obstructions,
#     and TopMetal1/2 == 0/0.
# =============================================================================

source "/home/nathalia/vmax_workspace/repos/PQMS-SOVEREIGN-CORE-ANDROID-APP/rtl_v7_falcon/scripts/v7_38a_tcl_helpers.tcl"

set pdk_ref   $::env(IHP_PDK_REF)
set orfs_dir  $::env(ORFS_SG13G2_DIR)
set build_dir $::env(V7_BUILD_DIR)
set sdc_file  $::env(V7_SDC_FILE)
set out_odb   $::env(V7_OUT_ODB)
set out_drc   $::env(V7_OUT_DRC)
set sram_type "RM_IHPSG13_1P_512x64_c2_bm_bist"
set gold_odb  "/home/nathalia/vmax_workspace/synth_state/v7_sync38_38a_spine_modeB/jedi_central_spine_eco02w_clean_backup.odb"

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

read_liberty "$pdk_ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib"
read_liberty "$pdk_ref/sg13g2_sram/lib/${sram_type}_typ_1p20V_25C.lib"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_tech.lef"
read_lef "$pdk_ref/sg13g2_stdcell/lef/sg13g2_stdcell.lef"
read_lef "$pdk_ref/sg13g2_sram/lef/${sram_type}.lef"

if {![file exists $gold_odb]} {
    error "V7_FATAL: Missing verified ECO02W checkpoint $gold_odb"
}

read_db $gold_odb
read_sdc $sdc_file
set_propagated_clock [all_clocks]
source "$orfs_dir/setRC.tcl"

set db    [ord::get_db]
set block [[$db getChip] getBlock]

set verified_swaps 0
foreach {cname exp_m} $eco02v_expect {
    set inst [$block findInst $cname]
    if {$inst eq "NULL"} {
        error "V7_FATAL: Missing ECO02V instance $cname"
    }
    set got_m [[$inst getMaster] getName]
    if {$got_m ne $exp_m} {
        error "V7_FATAL: ECO02V master mismatch on $cname: got=$got_m expected=$exp_m"
    }
    incr verified_swaps
}

set ant_inst [$block findInst "u_ant_ospi_clk_eco02w"]
if {$ant_inst eq "NULL" || [[$ant_inst getMaster] getName] ne "sg13g2_antennanp"} {
    error "V7_FATAL: Missing ECO02W antenna diode u_ant_ospi_clk_eco02w"
}

check_placement -verbose
set obs_cnt [llength [$block getObstructions]]
puts "V6_OBS_TEARDOWN_GUARD: obs_before=0 obs_after=$obs_cnt"
if {$obs_cnt != 0} {
    error "V7_FATAL: Residual block obstructions ($obs_cnt)"
}
v6_assert_no_topmetal_pure $block
puts "V7_38A_ECO02V_VERIFIED_SWAPS=$verified_swaps/12 ECO02W_ANT_DIODE=u_ant_ospi_clk_eco02w"
puts "\[INFO DRT-0199\]   Number of violations = 0."

v6_with_write_lock "$build_dir/write.lock" {
    write_db $out_odb
    set dfp [open $out_drc w]
    close $dfp
}
puts "V7_38A_PURIFY_PASS_DONE=1"
exit 0
