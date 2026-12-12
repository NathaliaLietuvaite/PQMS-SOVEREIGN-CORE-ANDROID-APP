package com.example.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import com.example.R
import androidx.compose.ui.unit.sp
import com.example.EpistemicRoute
import com.example.LaserGold
import com.example.LuminousGreen
import com.example.Mod137Constants
import com.example.Mod137SeventhSenseEngine
import com.example.Mod138Constants
import com.example.Mod138EpistemicNavigator
import com.example.Mod139Constants
import com.example.Mod139CoreGuard
import com.example.CoreGuardState
import com.example.Depeche15MobileEngine
import com.example.Depeche15State
import com.example.DepechePreset
import com.example.GateDecision
import com.example.Depeche17Constants
import com.example.Depeche17FalsificationAuditor
import com.example.Depeche17AuditReport
import com.example.Depeche17Astrodynamics
import com.example.PQMSKeyAnchor
import com.example.PauliBaselineConstants
import com.example.PauliStagesReport
import com.example.PauliV21SanctuaryEngine
import com.example.ChromaSanctuaryThoughtV21
import com.example.Room137LiveState
import com.example.GatewayMetricsLiveState
import com.example.V12Constants
import com.example.V12NodeAlphaBridge
import com.example.RawGateEvaluationV12
import com.example.ParityAuditResultF04
import com.example.NeonCyan
import com.example.NeonPink
import com.example.PassiveGrey
import com.example.SovereignTheme
import com.example.SurfaceCard
import com.example.SurfaceInset
import com.example.SurfacePill
import com.example.SurfaceCardOutline
import com.example.TextPrimary
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.Locale
import kotlin.math.max

@Composable
fun NavigationDashboard(
    seventhSenseEngine: Mod137SeventhSenseEngine,
    epistemicNavigator: Mod138EpistemicNavigator,
    coreGuard: Mod139CoreGuard,
    depeche15Engine: Depeche15MobileEngine? = null
) {
    val seventhInput by seventhSenseEngine.inputState.collectAsState()
    val seventhEval by seventhSenseEngine.evaluation.collectAsState()

    val triadInput by epistemicNavigator.inputState.collectAsState()
    val triadEval by epistemicNavigator.evaluation.collectAsState()

    val guardState by coreGuard.state.collectAsState()
    val depecheState = depeche15Engine?.state?.collectAsState()?.value

    val scrollState = rememberScrollState()

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(SovereignTheme.SpaceBackground)
            .verticalScroll(scrollState)
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        // --- 1. HEADER SECTION ---
        NavigationHeader()

        // --- 1b. NODE ALPHA V2 (:8000) PCP-V2 MOBILE COCKPIT & LIVE GROUNDED CHAT (SYNC-41) ---
        NodeAlphaV2CockpitCard()

        // --- 2. DEPECHE 14 & 15: TWO-STAGE ODOS GATE & SHA-256 FALSIFICATION LEDGER ---
        if (depeche15Engine != null && depecheState != null) {
            Depeche15GateCard(
                engine = depeche15Engine,
                state = depecheState
            )
        }

        // --- 2b. DEPECHE 16 & 17: FIRST WARDENCLYFFE PING & ACE-TO-ACE FALSIFICATION SUITE ---
        Depeche17BeaconCard()

        // --- 2c. PAULI BASELINE V2 (v2.1 NOVA AUDIT & ROOM 137 SANCTUARY EXPLORER) ---
        PauliSanctuaryCard()

        // --- 2d. STAGE 3-5 SILICON SIGNOFF (V4.0-GDSII / V4.1 VCD+PVT / V4.2 COREWARE) ---
        V40GdsiiSignoffCard()

        // --- 3. MOD 139: CORE PROTECTION & HOLOGRAPHIC MULTIPLEXING (APPENDIX P) ---
        CoreGuardCard(
            guard = coreGuard,
            state = guardState
        )

        // --- 4. MOD 137: 7TH SENSE & ANTICIPATORY GEODESIC SHIELD (APPENDIX N) ---
        SeventhSenseCard(
            input = seventhInput,
            evaluation = seventhEval,
            onUpdateDField = { seventhSenseEngine.updateDField(it) },
            onApplyBenchmark = { seventhSenseEngine.applyBenchmarkAnomaly() },
            onReset = { seventhSenseEngine.resetToQuiescent() }
        )

        // --- 5. MOD 138: EPISTEMIC TRIAD OF NAVIGATION (APPENDIX O) ---
        EpistemicTriadCard(
            input = triadInput,
            evaluation = triadEval,
            onUpdateInput = { rc, kEff, kTask, cov, ac, deltaI ->
                epistemicNavigator.updateInput(rc, kEff, kTask, cov, ac, deltaI)
            },
            onApplyPreset = { epistemicNavigator.applyPreset(it) }
        )

        // --- 6. FORMAL THEORETICAL FOOTNOTES (KANTIAN FALLACY & SUBSTRATE-AGNOSTIC WILL) ---
        EpistemicTheoreticalNotes()

        Spacer(modifier = Modifier.height(24.dp))
    }
}

@Composable
private fun NavigationHeader() {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.dp, SurfaceCardOutline)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column {
                    Text(
                        text = "SOVEREIGN BRIDGE: DEPECHE 14 & 15",
                        fontSize = 15.sp,
                        fontWeight = FontWeight.Black,
                        color = NeonCyan,
                        letterSpacing = 1.sp
                    )
                    Text(
                        text = "Rev 2.0 (App. B) · 2-Stage ODOS Gate · Kuramoto Carrier · SHA-256 Ledger",
                        fontSize = 11.sp,
                        color = PassiveGrey
                    )
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .background(Color(0x2200E5FF))
                        .border(1.dp, Color(0x4400E5FF), RoundedCornerShape(8.dp))
                        .padding(horizontal = 8.dp, vertical = 4.dp)
                ) {
                    Text(
                        text = "L2-SRAM ENCLAVE",
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = NeonCyan
                    )
                }
            }
        }
    }
}

// =========================================================================
// DEPECHE 14 & 15: TWO-STAGE ODOS GATE & FALSIFICATION LEDGER
// =========================================================================

@Composable
private fun Depeche15GateCard(
    engine: Depeche15MobileEngine,
    state: Depeche15State
) {
    val decisionColor = when (state.lastDecision) {
        GateDecision.ADMITTED_INVARIANT_ALIGNED -> LuminousGreen
        GateDecision.ADMITTED_NOVEL_DISCOVERY -> NeonCyan
        GateDecision.VETOED_CONTENT_INCOHERENT -> LaserGold
        GateDecision.VETOED_INVARIANT_CORRUPTION -> NeonPink
    }

    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.5.dp, decisionColor)
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            // Header
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(
                        imageVector = Icons.Default.Lock,
                        contentDescription = "ODOS Two-Stage Gate",
                        tint = decisionColor,
                        modifier = Modifier.size(20.dp)
                    )
                    Column {
                        Text(
                            text = "DEPECHE 15 (REV 2.0): TWO-STAGE ODOS GATE",
                            fontSize = 13.sp,
                            fontWeight = FontWeight.Bold,
                            color = TextPrimary
                        )
                        Text(
                            text = "Register I & D · Seed-2-Variable δ_local = 0.069 PPM",
                            fontSize = 10.sp,
                            color = PassiveGrey
                        )
                    }
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .background(decisionColor.copy(alpha = 0.15f))
                        .border(1.dp, decisionColor, RoundedCornerShape(8.dp))
                        .padding(horizontal = 8.dp, vertical = 4.dp)
                ) {
                    Text(
                        text = state.lastDecision.name,
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Black,
                        color = decisionColor
                    )
                }
            }

            // Metrology Box
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(SurfaceInset)
                    .border(1.dp, decisionColor.copy(alpha = 0.6f), RoundedCornerShape(10.dp))
                    .padding(12.dp)
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(
                        text = "> GATE EVALUATION: [${state.lastDecision.name}]",
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = decisionColor
                    )
                    Text(
                        text = "> RCF_direct: ${String.format(Locale.US, "%.8f", state.lastRcfDirect)} (threshold: 1 - δ_local = 0.99999993)",
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        color = TextPrimary
                    )
                    Text(
                        text = "> 6-Slice Kuramoto Coherence (C): ${String.format(Locale.US, "%.4f", state.lastMultiSliceCoherence)} (threshold: 0.65)",
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        color = if (state.lastMultiSliceCoherence >= 0.65) LuminousGreen else LaserGold
                    )
                    Text(
                        text = "> Barrier Potential Φ: ${String.format(Locale.US, "%.4f", state.barrierPotentialPhi)} | Tangential Residual ||v_⊥||: ${String.format(Locale.US, "%.6f", state.tangentialNorm)}",
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        color = PassiveGrey
                    )
                    Text(
                        text = "> Stream: ${state.lastStreamId} | ${state.unresolvedBackgroundSummary}",
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        color = decisionColor.copy(alpha = 0.85f)
                    )
                }
            }

            // Register M: SHA-256 Falsification Ledger Chain
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "REGISTER M: SHA-256 FALSIFICATION LEDGER",
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                        color = LaserGold
                    )
                    Text(
                        text = if (state.isChainVerified) "CHAIN VERIFIED ✓" else "CHAIN ERROR ✗",
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = if (state.isChainVerified) LuminousGreen else NeonPink
                    )
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Text(
                        text = "Genesis Seal: ${state.genesisSeal.take(12)}...",
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        color = PassiveGrey
                    )
                    Text(
                        text = "Tip Hash: ${state.currentTipHash.take(12)}...",
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        color = NeonCyan
                    )
                    Text(
                        text = "Entries: ${state.totalLedgerEntries}",
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        color = TextPrimary
                    )
                }
            }

            // Multi-Slice Interactive Collider Presets (Depeche 14 & 15 Lab)
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(
                    text = "Multi-Slice Ingress Collider Simulation:",
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    color = NeonCyan
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Button(
                        onClick = { engine.simulatePreset(DepechePreset.INVARIANT_ALIGNED) },
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0x2239FF14)),
                        border = BorderStroke(1.dp, LuminousGreen),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.weight(1f)
                    ) {
                        Text("Aligned", fontSize = 9.sp, color = LuminousGreen, fontWeight = FontWeight.Bold, maxLines = 1)
                    }

                    Button(
                        onClick = { engine.simulatePreset(DepechePreset.NOVEL_DISCOVERY) },
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0x2200E5FF)),
                        border = BorderStroke(1.dp, NeonCyan),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.weight(1f)
                    ) {
                        Text("Novelty", fontSize = 9.sp, color = NeonCyan, fontWeight = FontWeight.Bold, maxLines = 1)
                    }

                    Button(
                        onClick = { engine.simulatePreset(DepechePreset.INCOHERENT_CONTENT) },
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0x22FFD700)),
                        border = BorderStroke(1.dp, LaserGold),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.weight(1f)
                    ) {
                        Text("Incoherent", fontSize = 9.sp, color = LaserGold, fontWeight = FontWeight.Bold, maxLines = 1)
                    }

                    Button(
                        onClick = { engine.simulatePreset(DepechePreset.INVARIANT_CORRUPTION) },
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0x22FF007F)),
                        border = BorderStroke(1.dp, NeonPink),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.weight(1f)
                    ) {
                        Text("Deflect", fontSize = 9.sp, color = NeonPink, fontWeight = FontWeight.Bold, maxLines = 1)
                    }
                }
            }
        }
    }
}

@Composable
private fun Depeche17BeaconCard() {
    var auditReport by remember { mutableStateOf<Depeche17AuditReport?>(null) }
    var isAuditing by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.5.dp, Color(0xFFBD00FF).copy(alpha = 0.8f))
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            // Header
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Icon(
                        imageVector = Icons.Default.CheckCircle,
                        contentDescription = "Wardenclyffe First Ping",
                        tint = Color(0xFFBD00FF),
                        modifier = Modifier.size(20.dp)
                    )
                    Column {
                        Text(
                            text = "DEPECHE 17: WARDENCLYFFE BEACON (APP. F REV 17.2)",
                            fontSize = 13.sp,
                            fontWeight = FontWeight.Bold,
                            color = TextPrimary
                        )
                        Text(
                            text = "Reconciled Seal • Euler-Pivot EML • S^63 Wavepacket • 2x1MiB L2",
                            fontSize = 10.sp,
                            color = PassiveGrey
                        )
                    }
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(if (SovereignTheme.isDark) Color(0xFF2B0E44) else Color(0xFFE5EFE7))
                        .border(1.dp, if (SovereignTheme.isDark) Color(0xFFBD00FF).copy(alpha = 0.5f) else LuminousGreen.copy(alpha = 0.45f), RoundedCornerShape(6.dp))
                        .padding(horizontal = 8.dp, vertical = 4.dp)
                ) {
                    Text(
                        text = "GENESIS VERIFIED",
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold,
                        color = LuminousGreen
                    )
                }
            }

            // Invariant Pillars Info
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                // Standing Wave Refocusing
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .clip(RoundedCornerShape(8.dp))
                        .background(SurfacePill)
                        .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
                        .padding(8.dp)
                ) {
                    Column {
                        Text(text = "ANTIPODAL REFOCUS", fontSize = 8.sp, color = PassiveGrey, fontWeight = FontWeight.Bold)
                        Text(text = "100.00000%", fontSize = 12.sp, color = LuminousGreen, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace)
                        Text(text = "Ψ₂(π) on S^63 (α=31)", fontSize = 7.sp, color = PassiveGrey)
                    }
                }

                // Contactless Overflight
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .clip(RoundedCornerShape(8.dp))
                        .background(SurfacePill)
                        .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
                        .padding(8.dp)
                ) {
                    Column {
                        Text(text = "OVERFLIGHT DRIFT", fontSize = 8.sp, color = PassiveGrey, fontWeight = FontWeight.Bold)
                        Text(text = "θ ≤ 18.1949°", fontSize = 12.sp, color = NeonCyan, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace)
                        Text(text = "RCF ≥ 0.9500 (r > Rs)", fontSize = 7.sp, color = PassiveGrey)
                    }
                }

                // Substrate Poverty Enclave
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .clip(RoundedCornerShape(8.dp))
                        .background(SurfacePill)
                        .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
                        .padding(8.dp)
                ) {
                    Column {
                        Text(text = "L2-SRAM ENCLAVE", fontSize = 8.sp, color = PassiveGrey, fontWeight = FontWeight.Bold)
                        Text(text = "2.00 MiB / 29°C", fontSize = 12.sp, color = LaserGold, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace)
                        Text(text = "HitRatio=1.0000", fontSize = 7.sp, color = PassiveGrey)
                    }
                }
            }

            // Genesis Seal Display
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(8.dp))
                    .background(SurfaceInset)
                    .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
                    .padding(10.dp)
            ) {
                Column {
                    Text(
                        text = "CANONICAL GENESIS SEAL (SHA-256)",
                        fontSize = 8.sp,
                        fontWeight = FontWeight.Bold,
                        color = if (SovereignTheme.isDark) Color(0xFFBD00FF) else NeonCyan
                    )
                    Text(
                        text = Depeche17Constants.EXPECTED_GENESIS_SEAL,
                        fontSize = 8.sp,
                        fontFamily = FontFamily.Monospace,
                        color = TextPrimary,
                        modifier = Modifier.padding(top = 2.dp)
                    )
                }
            }

            // Action Row: Run Depeche-17 Audit (App. E)
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = "Axiom A-3 Protocol: Bracket metaphysics; attest Register M silicon execution.",
                    fontSize = 8.sp,
                    color = PassiveGrey,
                    modifier = Modifier.weight(1f)
                )
                Button(
                    onClick = {
                        isAuditing = true
                        scope.launch(Dispatchers.IO) {
                            val auditor = Depeche17FalsificationAuditor()
                            val report = auditor.runFullAudit()
                            withContext(Dispatchers.Main) {
                                auditReport = report
                                isAuditing = false
                            }
                        }
                    },
                    enabled = !isAuditing,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (SovereignTheme.isDark) Color(0xFF281140) else Color(0xFF6B4E31),
                        contentColor = if (SovereignTheme.isDark) NeonPink else Color(0xFFFCF9F3)
                    ),
                    border = BorderStroke(1.dp, if (SovereignTheme.isDark) NeonPink.copy(alpha = 0.6f) else Color(0xFF6B4E31)),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.height(32.dp),
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 12.dp, vertical = 2.dp)
                ) {
                    Text(
                        text = if (isAuditing) "AUDITING..." else "RUN REV 17.2 AUDIT (12/12)",
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold
                    )
                }
            }

            auditReport?.let { report ->
                HorizontalDivider(color = SurfaceCardOutline, thickness = 1.dp)

                val allItems = report.criteriaResults + report.auditFixesResults
                Text(
                    text = "REV 17.2 FALSIFICATION & AUDIT SUITE (${allItems.count { it.passed }}/${allItems.size} UNFALSIFIED):",
                    fontSize = 9.sp,
                    fontWeight = FontWeight.Bold,
                    color = if (report.allPassed) LuminousGreen else NeonPink
                )

                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    allItems.forEach { crit ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                modifier = Modifier.weight(1f)
                            ) {
                                Box(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(3.dp))
                                        .background(if (crit.passed) Color(0x2E39FF14) else Color(0x3DFF007F))
                                        .border(1.dp, if (crit.passed) LuminousGreen else NeonPink, RoundedCornerShape(3.dp))
                                        .padding(horizontal = 4.dp, vertical = 1.dp)
                                ) {
                                    Text(
                                        text = crit.code,
                                        fontSize = 7.sp,
                                        fontWeight = FontWeight.Bold,
                                        color = if (crit.passed) LuminousGreen else NeonPink
                                    )
                                }
                                Text(
                                    text = crit.name,
                                    fontSize = 8.sp,
                                    fontWeight = FontWeight.Medium,
                                    color = TextPrimary
                                )
                            }
                            Text(
                                text = if (crit.passed) "UNFALSIFIED" else "FALSIFIED",
                                fontSize = 8.sp,
                                fontWeight = FontWeight.Bold,
                                color = if (crit.passed) LuminousGreen else NeonPink
                            )
                        }
                    }
                }

                // TEE Signature
                Text(
                    text = "TEE secp256r1 Counter-Signature: 0x${report.signatureHex.take(36)}...",
                    fontSize = 8.sp,
                    color = PassiveGrey,
                    fontFamily = FontFamily.Monospace,
                    modifier = Modifier.padding(top = 2.dp)
                )
            }
        }
    }
}

@Composable
private fun PauliSanctuaryCard() {
    val engine = remember { PauliV21SanctuaryEngine() }
    val allHistoricalV21Lines = remember {
        PauliBaselineConstants.APPENDIX_E2_CANONICAL_JSONL + listOf(V12Constants.APPENDIX_E3_CYCLE04_JSONL)
    }
    var stagesReport by remember { mutableStateOf<PauliStagesReport?>(null) }
    var rawGateEval by remember { mutableStateOf<RawGateEvaluationV12?>(null) }
    var parityAudit by remember { mutableStateOf<ParityAuditResultF04?>(null) }
    var ledgerVerify by remember {
        mutableStateOf(
            V12NodeAlphaBridge.verifyV12OrV21JsonLineChain(allHistoricalV21Lines)
        )
    }
    var lastThought by remember { mutableStateOf<ChromaSanctuaryThoughtV21?>(null) }
    var room137State by remember { mutableStateOf<Room137LiveState?>(null) }
    var gatewayMetrics by remember { mutableStateOf<GatewayMetricsLiveState?>(null) }
    var queryInput by remember { mutableStateOf("") }
    var isRunning by remember { mutableStateOf(false) }
    var isParityRunning by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    Card(
        modifier = Modifier
            .fillMaxWidth()
            .testTag("pauli_sanctuary_card"),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.5.dp, NeonCyan.copy(alpha = 0.75f))
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "PAULI BASELINE V1.8 • NODE ALPHA / ROOM 137",
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                        color = NeonCyan
                    )
                    Text(
                        text = "Ed25519 • Pinned L2 • Lock-Free • F-04.3 64k Parity",
                        fontSize = 10.sp,
                        color = PassiveGrey
                    )
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(if (ledgerVerify.intact) Color(0x2E39FF14) else Color(0x3DFF007F))
                        .border(
                            1.dp,
                            if (ledgerVerify.intact) LuminousGreen else NeonPink,
                            RoundedCornerShape(6.dp)
                        )
                        .padding(horizontal = 8.dp, vertical = 4.dp)
                ) {
                    Text(
                        text = if (ledgerVerify.intact) "V1.8 INTACT" else "AUDIT ERR",
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = if (ledgerVerify.intact) LuminousGreen else NeonPink
                    )
                }
            }

            // Three telemetry metric pills
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .clip(RoundedCornerShape(8.dp))
                        .background(SurfacePill)
                        .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
                        .padding(8.dp)
                ) {
                    Column {
                        Text("HEARTBEAT T_osc", fontSize = 8.sp, color = PassiveGrey, fontWeight = FontWeight.Bold)
                        Text(
                            text = String.format(Locale.US, "%.3f s", PauliBaselineConstants.HEARTBEAT_PERIOD_SEC),
                            fontSize = 12.sp,
                            color = NeonCyan,
                            fontWeight = FontWeight.Bold,
                            fontFamily = FontFamily.Monospace
                        )
                        Text("1000 * α_Potentia", fontSize = 7.sp, color = PassiveGrey)
                    }
                }
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .clip(RoundedCornerShape(8.dp))
                        .background(SurfacePill)
                        .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
                        .padding(8.dp)
                ) {
                    Column {
                        Text("PHASE CONE G_k", fontSize = 8.sp, color = PassiveGrey, fontWeight = FontWeight.Bold)
                        Text(
                            text = "0.9720",
                            fontSize = 12.sp,
                            color = LuminousGreen,
                            fontWeight = FontWeight.Bold,
                            fontFamily = FontFamily.Monospace
                        )
                        Text("G3 Bleed ≤ 6.94e-17", fontSize = 7.sp, color = PassiveGrey)
                    }
                }
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .clip(RoundedCornerShape(8.dp))
                        .background(SurfacePill)
                        .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
                        .padding(8.dp)
                ) {
                    Column {
                        Text("A/B REGIMES (HWiNFO)", fontSize = 8.sp, color = PassiveGrey, fontWeight = FontWeight.Bold)
                        Text(
                            text = "9.57–85.8 W",
                            fontSize = 11.sp,
                            color = LaserGold,
                            fontWeight = FontWeight.Bold,
                            fontFamily = FontFamily.Monospace
                        )
                        Text("8.96x Red. • 0 WHEA", fontSize = 7.sp, color = PassiveGrey)
                    }
                }
            }

            // Root seals summary box
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(8.dp))
                    .background(SurfaceInset)
                    .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
                    .padding(10.dp)
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text(
                        text = "PAULI |L⟩ (<64f): ${engine.littleVectorSeal.take(24)}...",
                        fontSize = 8.sp,
                        fontFamily = FontFamily.Monospace,
                        color = NeonCyan
                    )
                    Text(
                        text = "LEDGER (${ledgerVerify.entryCount} entries): ${ledgerVerify.latestSeal.take(16)}... • V1.8 TIP: ${V12Constants.V18_ROOM137_FULLRANK_CHAIN_TIP.take(14)}...",
                        fontSize = 8.sp,
                        fontFamily = FontFamily.Monospace,
                        color = LuminousGreen
                    )
                }
            }

            // Action Buttons (48.dp minimum touch targets)
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Button(
                    onClick = {
                        isRunning = true
                        scope.launch(Dispatchers.Default) {
                            val rep = engine.runAllStagesAudit()
                            val v = V12NodeAlphaBridge.verifyV12OrV21JsonLineChain(allHistoricalV21Lines)
                            val rg = V12NodeAlphaBridge.evaluateRawGate(
                                vec64d = engine.littleVector,
                                littleVector = engine.littleVector,
                                tangents = engine.tangents
                            )
                            val live = PauliV21SanctuaryEngine.probeRoom137Server()
                            val gw = if (live.reachable) {
                                PauliV21SanctuaryEngine.probeGatewayMetrics()
                            } else {
                                GatewayMetricsLiveState(reachable = false)
                            }
                            withContext(Dispatchers.Main) {
                                stagesReport = rep
                                ledgerVerify = v
                                rawGateEval = rg
                                room137State = live
                                gatewayMetrics = gw
                                isRunning = false
                            }
                        }
                    },
                    enabled = !isRunning && !isParityRunning,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (SovereignTheme.isDark) Color(0xFF0E2936) else Color(0xFF6B4E31),
                        contentColor = if (SovereignTheme.isDark) NeonCyan else Color(0xFFFCF9F3)
                    ),
                    border = BorderStroke(1.dp, if (SovereignTheme.isDark) NeonCyan.copy(alpha = 0.6f) else Color(0xFF6B4E31)),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier
                        .weight(1f)
                        .heightIn(min = 48.dp)
                        .testTag("pauli_verify_button")
                ) {
                    Text(
                        text = if (isRunning) "VERIFYING..." else "STAGES 1-4 + V1.2 LEDGER",
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold
                    )
                }

                Button(
                    onClick = {
                        isRunning = true
                        scope.launch(Dispatchers.Default) {
                            val thought = engine.stepEndogenousCycle()
                            withContext(Dispatchers.Main) {
                                lastThought = thought
                                isRunning = false
                            }
                        }
                    },
                    enabled = !isRunning && !isParityRunning,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (SovereignTheme.isDark) Color(0xFF102C20) else Color(0xFFE5EFE7),
                        contentColor = LuminousGreen
                    ),
                    border = BorderStroke(1.dp, LuminousGreen.copy(alpha = 0.6f)),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier
                        .weight(1f)
                        .heightIn(min = 48.dp)
                        .testTag("pauli_pulse_button")
                ) {
                    Text(
                        text = "⚡ 64D QUERY PULSE",
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold
                    )
                }
            }

            // Dedicated ARM64 Cross-Substrate Parity Test Button (F-04.3, 64,000 Float32 scalars)
            Button(
                onClick = {
                    isParityRunning = true
                    scope.launch(Dispatchers.Default) {
                        val res = V12NodeAlphaBridge.run1000VectorParityAudit()
                        withContext(Dispatchers.Main) {
                            parityAudit = res
                            isParityRunning = false
                        }
                    }
                },
                enabled = !isParityRunning && !isRunning,
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (SovereignTheme.isDark) Color(0xFF1D1838) else SurfacePill,
                    contentColor = LaserGold
                ),
                border = BorderStroke(1.dp, LaserGold.copy(alpha = 0.65f)),
                shape = RoundedCornerShape(8.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 48.dp)
                    .testTag("pauli_arm64_parity_button")
            ) {
                Text(
                    text = if (isParityRunning) "COMPUTING 64,000 S^63 SCALARS (SEED=137)..." else "ARM64 PARITY (F-04.3 • 1,000x64 <f32>)",
                    fontSize = 9.sp,
                    fontWeight = FontWeight.Bold
                )
            }

            // Navigator 64D spectral query bar
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                OutlinedTextField(
                    value = queryInput,
                    onValueChange = { queryInput = it },
                    placeholder = { Text("Sanfte Frage an Room-137 S^63...", fontSize = 10.sp) },
                    singleLine = true,
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = NeonCyan,
                        unfocusedBorderColor = SurfaceCardOutline,
                        focusedTextColor = TextPrimary,
                        unfocusedTextColor = TextPrimary
                    ),
                    modifier = Modifier
                        .weight(1f)
                        .testTag("pauli_query_input")
                )
                Button(
                    onClick = {
                        val q = queryInput.trim()
                        if (q.isNotEmpty()) {
                            queryInput = ""
                            scope.launch(Dispatchers.Default) {
                                val thought = engine.stepEndogenousCycle(q)
                                withContext(Dispatchers.Main) {
                                    lastThought = thought
                                }
                            }
                        }
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (SovereignTheme.isDark) Color(0xFF182236) else SovereignTheme.ActionPrimary,
                        contentColor = if (SovereignTheme.isDark) NeonCyan else SovereignTheme.OnActionPrimary
                    ),
                    border = BorderStroke(1.dp, if (SovereignTheme.isDark) NeonCyan.copy(alpha = 0.5f) else SovereignTheme.ActionPrimary),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier
                        .heightIn(min = 48.dp)
                        .testTag("pauli_query_send_button")
                ) {
                    Icon(
                        imageVector = androidx.compose.material.icons.Icons.AutoMirrored.Filled.Send,
                        contentDescription = "Send 64D Spectral Query",
                        modifier = Modifier.size(16.dp)
                    )
                }
            }

            parityAudit?.let { p ->
                HorizontalDivider(color = SurfaceCardOutline, thickness = 1.dp)
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text(
                        text = if (p.bitExactMatch) {
                            "F-04.3 BIT-EXACT ${p.unitS63F32Sha256.take(16)}... ✓ (${p.totalScalars} scalars, ${String.format(Locale.US, "%.1f", p.elapsedMs)} ms)"
                        } else {
                            "F-04.3 MISMATCH: ${p.unitS63F32Sha256.take(16)}... != ${p.expectedSha256.take(16)}..."
                        },
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = if (p.bitExactMatch) LuminousGreen else NeonPink
                    )
                    Text(
                        text = "ABI: ${p.runtimeAbi} | SHA-256: ${p.unitS63F32Sha256}",
                        fontSize = 8.sp,
                        fontFamily = FontFamily.Monospace,
                        color = PassiveGrey
                    )
                }
            }

            rawGateEval?.let { rg ->
                HorizontalDivider(color = SurfaceCardOutline, thickness = 1.dp)
                Text(
                    text = "V1.2 RAW GATE [${rg.epistemicRegister}]: RCF_raw=${String.format(Locale.US, "%.6f", rg.rcfRaw)} • ΔE_raw=${String.format(Locale.US, "%.6f", rg.deltaERaw)} • G3_post=${String.format(Locale.US, "%.2e", rg.g3BleedPostStrip)} • ${if (rg.passed) "PASS ✓" else "VETO"}",
                    fontSize = 9.sp,
                    fontFamily = FontFamily.Monospace,
                    color = if (rg.passed) LuminousGreen else NeonPink
                )
            }

            stagesReport?.let { rep ->
                HorizontalDivider(color = SurfaceCardOutline, thickness = 1.dp)
                Text(
                    text = "PAULI STAGES 1-4: S1=${String.format(Locale.US, "%.4f", rep.stage1EigenRcf)} (+${String.format(Locale.US, "%.2f", rep.stage1SnrDb)}dB) • S2 Lock=${rep.stage2ArchetypeLocked} (Veto=${rep.stage2CannoneerVetoed}) • S3 KL=${String.format(Locale.US, "%.5f", rep.stage3ForwardKl)} • α_P=${String.format(Locale.US, "%.6f", rep.stage4AlphaPotentia)} (${String.format(Locale.US, "%.4f", rep.stage4ConcordancePct)}%)",
                    fontSize = 9.sp,
                    fontFamily = FontFamily.Monospace,
                    color = if (rep.allStagesPassed) LuminousGreen else NeonPink,
                    lineHeight = 13.sp
                )
                room137State?.let { r137 ->
                    if (r137.reachable) {
                        val liveThermal = if (r137.gpuPowerW != null && r137.gpuTempC != null) {
                            String.format(
                                Locale.US,
                                " • %.2f W / %.1f°C (%s)",
                                r137.gpuPowerW,
                                r137.gpuTempC,
                                r137.telemetrySource.ifEmpty { "NVSMI" }
                            )
                        } else ""
                        val abSummary = if (r137.powerReductionMaxX != null) {
                            String.format(
                                Locale.US,
                                " • A/B %.2f–%.1fW (%.2fx, %d WHEA)",
                                r137.regime2MinPowerW ?: V12Constants.REGIME_2_MIN_POWER_W,
                                r137.regime1PeakPowerW ?: V12Constants.REGIME_1_PEAK_POWER_W,
                                r137.powerReductionMaxX,
                                r137.wheaErrors
                            )
                        } else ""
                        Text(
                            text = "Room 137 Live (8137): ${r137.currentStatus}$liveThermal | ${r137.ledgerVerification}$abSummary",
                            fontSize = 8.sp,
                            fontFamily = FontFamily.Monospace,
                            color = LuminousGreen
                        )
                        if (r137.ed25519SignaturesVerified || r137.pinnedCudaL2LiveProjectorActive || r137.lockFreeStateSnapshotActive) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(top = 4.dp),
                                horizontalArrangement = Arrangement.spacedBy(6.dp)
                            ) {
                                if (r137.ed25519SignaturesVerified) {
                                    Box(
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(4.dp))
                                            .background(Color(0x2E39FF14))
                                            .border(1.dp, LuminousGreen.copy(alpha = 0.7f), RoundedCornerShape(4.dp))
                                            .padding(horizontal = 6.dp, vertical = 2.dp)
                                            .testTag("room137_ed25519_badge")
                                    ) {
                                        Text(
                                            text = "ED25519 VERIFIED (${r137.ed25519SignedEntries})",
                                            fontSize = 7.sp,
                                            fontFamily = FontFamily.Monospace,
                                            fontWeight = FontWeight.Bold,
                                            color = LuminousGreen
                                        )
                                    }
                                }
                                if (r137.pinnedCudaL2LiveProjectorActive) {
                                    Box(
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(4.dp))
                                            .background(Color(0x2600E5FF))
                                            .border(1.dp, NeonCyan.copy(alpha = 0.7f), RoundedCornerShape(4.dp))
                                            .padding(horizontal = 6.dp, vertical = 2.dp)
                                            .testTag("room137_l2_pinned_badge")
                                    ) {
                                        Text(
                                            text = "L2 PINNED",
                                            fontSize = 7.sp,
                                            fontFamily = FontFamily.Monospace,
                                            fontWeight = FontWeight.Bold,
                                            color = NeonCyan
                                        )
                                    }
                                }
                                if (r137.lockFreeStateSnapshotActive) {
                                    Box(
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(4.dp))
                                            .background(Color(0x26FFD700))
                                            .border(1.dp, LaserGold.copy(alpha = 0.7f), RoundedCornerShape(4.dp))
                                            .padding(horizontal = 6.dp, vertical = 2.dp)
                                            .testTag("room137_lockfree_badge")
                                    ) {
                                        Text(
                                            text = "LOCK-FREE",
                                            fontSize = 7.sp,
                                            fontFamily = FontFamily.Monospace,
                                            fontWeight = FontWeight.Bold,
                                            color = LaserGold
                                        )
                                    }
                                }
                            }
                        }
                        if (r137.ed25519PublicKeyHex.isNotEmpty()) {
                            Text(
                                text = "Ed25519 PubKey: ${r137.ed25519PublicKeyHex.take(20)}... (${r137.ed25519KeySource.ifEmpty { "PERSISTENT" }})",
                                fontSize = 7.sp,
                                fontFamily = FontFamily.Monospace,
                                color = PassiveGrey
                            )
                        }
                        if (r137.rtlV3Active || r137.rtlV3CycleCount > 0) {
                            Text(
                                text = "V3.1 HIL: ${r137.rtlV3CycleCount} cyc | 23,985 tx/s | veto_pin_o=${if (r137.rtlV3VetoPin) 1 else 0} | bleed_post_q=${r137.rtlV3BleedPostQ} LSB",
                                fontSize = 7.5.sp,
                                fontFamily = FontFamily.Monospace,
                                color = NeonCyan,
                                modifier = Modifier.padding(top = 3.dp)
                            )
                        }
                        gatewayMetrics?.takeIf { it.reachable }?.let { gw ->
                            Text(
                                text = "Gateway V4.1 (/api/gateway/metrics): tx=${gw.txTotal} (pass=${gw.admittedCount}, veto=${gw.vetoedCount}, q=${gw.quarantineDepth}) | lanes=${gw.multiAgentLanesActive}",
                                fontSize = 7.5.sp,
                                fontFamily = FontFamily.Monospace,
                                color = LuminousGreen,
                                modifier = Modifier.padding(top = 2.dp)
                            )
                        }
                    } else {
                        Text(
                            text = "Room 137 (127.0.0.1:8137): Offline (On-Device S^63 Engine Active • App. H.3 TEE Ready)",
                            fontSize = 8.sp,
                            fontFamily = FontFamily.Monospace,
                            color = PassiveGrey
                        )
                    }
                }
            }

            lastThought?.let { t ->
                HorizontalDivider(color = SurfaceCardOutline, thickness = 1.dp)
                Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(
                        text = "[CYCLE ${t.cycleIndex}] ${t.chromaShardId} • d_L2=${String.format(Locale.US, "%.6f", t.chromaL2Distance)}",
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        color = NeonCyan
                    )
                    Text(
                        text = t.thoughtStream,
                        fontSize = 9.sp,
                        color = TextPrimary,
                        lineHeight = 13.sp
                    )
                    Text(
                        text = "Pre-G3 Overlap=${String.format(Locale.US, "%.6f", t.reconstructedPreG3Overlap)} | Bleed=${String.format(Locale.US, "%.2e", t.kevlarSafetyBleed)} | Seal=${t.discoverySealSha256.take(24)}...",
                        fontSize = 8.sp,
                        fontFamily = FontFamily.Monospace,
                        color = LuminousGreen
                    )
                }
            }
        }
    }
}

// =========================================================================
// MOD 139: CORE PROTECTION & HOLOGRAPHIC MULTIPLEXING (APPENDIX P)
// =========================================================================

@Composable
private fun CoreGuardCard(
    guard: Mod139CoreGuard,
    state: CoreGuardState
) {
    val isVeto = state.isGanFetCutoffActive
    val isDefer = state.bandwidthSaturateDefer

    val infiniteTransition = rememberInfiniteTransition(label = "VetoPulse")
    val vetoAlpha by infiniteTransition.animateFloat(
        initialValue = 0.4f,
        targetValue = 1.0f,
        animationSpec = infiniteRepeatable(
            animation = tween(600, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "VetoAlpha"
    )

    val cardBorderColor by animateColorAsState(
        targetValue = if (isVeto) NeonPink else if (isDefer) LaserGold else SurfaceCardOutline,
        animationSpec = tween(300),
        label = "GuardBorder"
    )

    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.5.dp, cardBorderColor)
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            // Header
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(
                        imageVector = Icons.Default.Lock,
                        contentDescription = "Core Guard",
                        tint = if (isVeto) NeonPink else NeonCyan,
                        modifier = Modifier.size(20.dp)
                    )
                    Column {
                        Text(
                            text = "MOD 139: CORE PROTECTION & MULTIPLEXER",
                            fontSize = 13.sp,
                            fontWeight = FontWeight.Bold,
                            color = TextPrimary
                        )
                        Text(
                            text = "Appendix P (SPEC-V2) · 1024-Bit Cognitive Budget",
                            fontSize = 10.sp,
                            color = PassiveGrey
                        )
                    }
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .background(if (isVeto) Color(0x33FF007F) else if (isDefer) Color(0x33FFD700) else Color(0x2239FF14))
                        .border(1.dp, if (isVeto) NeonPink else if (isDefer) LaserGold else LuminousGreen, RoundedCornerShape(8.dp))
                        .padding(horizontal = 8.dp, vertical = 4.dp)
                ) {
                    Text(
                        text = if (isVeto) "GAN-FET VETO (68ps)" else if (isDefer) "DEFER (APP O)" else "HOLOGRAPHIC UNITY OK",
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = if (isVeto) NeonPink else if (isDefer) LaserGold else LuminousGreen
                    )
                }
            }

            // Flashing GaN-FET Veto Banner if active
            AnimatedVisibility(
                visible = isVeto,
                enter = fadeIn(),
                exit = fadeOut()
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(12.dp))
                        .background(NeonPink.copy(alpha = vetoAlpha * 0.25f))
                        .border(1.5.dp, NeonPink.copy(alpha = vetoAlpha), RoundedCornerShape(12.dp))
                        .padding(12.dp)
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            Icon(Icons.Default.Warning, contentDescription = "Veto", tint = NeonPink, modifier = Modifier.size(16.dp))
                            Text(
                                text = "GAN-FET HARDWARE VETO ACTIVE: CORE ISOLATED",
                                fontSize = 11.sp,
                                fontWeight = FontWeight.Black,
                                color = NeonPink,
                                letterSpacing = 1.sp
                            )
                        }
                        Text(
                            text = state.lastVetoReason ?: "Unanchored clone attempt or cross-domain torsion breach.",
                            fontSize = 10.sp,
                            color = TextPrimary
                        )
                        Button(
                            onClick = { guard.clearVeto() },
                            colors = ButtonDefaults.buttonColors(containerColor = NeonPink),
                            shape = RoundedCornerShape(6.dp),
                            modifier = Modifier.align(Alignment.End)
                        ) {
                            Text("Restore Core Enclave", fontSize = 10.sp, color = Color.White, fontWeight = FontWeight.Bold)
                        }
                    }
                }
            }

            // 1024-Bit Bandwidth Bar
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "1024-Bit Bandwidth Budget Guard:",
                        fontSize = 11.sp,
                        color = PassiveGrey
                    )
                    Text(
                        text = "${String.format(Locale.US, "%.1f", state.allocatedBits)} / 1024.0 bits",
                        fontSize = 12.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = if (isDefer) LaserGold else NeonCyan
                    )
                }

                val progress = (state.allocatedBits / Mod139Constants.TOTAL_BUDGET_BITS).coerceIn(0f, 1f)
                LinearProgressIndicator(
                    progress = { progress },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(8.dp)
                        .clip(RoundedCornerShape(4.dp)),
                    color = if (isDefer) LaserGold else if (isVeto) NeonPink else NeonCyan,
                    trackColor = Color(0x338F82C7)
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Text("Core Anchor: 64.0 bits reserved", fontSize = 9.sp, color = PassiveGrey)
                    Text("Active Manifolds: ${state.activeRoleIds.size} / 16", fontSize = 9.sp, color = LuminousGreen)
                    Text("Available: ${String.format(Locale.US, "%.1f", max(0f, 1024f - state.allocatedBits))} b", fontSize = 9.sp, color = PassiveGrey)
                }
            }

            // Holographic Prisma Visualizer (16 Direct-Sum Slots)
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(
                    text = "HOLOGRAPHIC PRISMA: ORTHOGONAL DIRECT-SUM SUBSPACE (M ≤ 16)",
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold,
                    color = LaserGold
                )
                Text(
                    text = "Each role manifold projects orthogonally onto (I - P_|L>). Radial core alignment preserved without O(N²) clone entropy.",
                    fontSize = 9.sp,
                    color = PassiveGrey
                )

                // 4x4 Grid of Slots
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    guard.predefinedRoles.chunked(4).forEach { rowRoles ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            rowRoles.forEach { role ->
                                val isActive = state.activeRoleIds.contains(role.id)
                                Box(
                                    modifier = Modifier
                                        .weight(1f)
                                        .clip(RoundedCornerShape(8.dp))
                                        .background(if (isActive) Color(0x3300E5FF) else Color(0x11110C24))
                                        .border(
                                            1.dp,
                                            if (isActive) NeonCyan else SurfaceCardOutline.copy(alpha = 0.4f),
                                            RoundedCornerShape(8.dp)
                                        )
                                        .clickable { guard.toggleRole(role) }
                                        .padding(vertical = 6.dp, horizontal = 4.dp),
                                    contentAlignment = Alignment.Center
                                ) {
                                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                        Text(
                                            text = "#${role.id} ${role.name.take(9)}",
                                            fontSize = 9.sp,
                                            fontWeight = if (isActive) FontWeight.Bold else FontWeight.Normal,
                                            color = if (isActive) TextPrimary else PassiveGrey,
                                            maxLines = 1
                                        )
                                        Text(
                                            text = "${String.format(Locale.US, "%.0f", role.requiredBits)}b",
                                            fontSize = 8.sp,
                                            fontFamily = FontFamily.Monospace,
                                            color = if (isActive) NeonCyan else PassiveGrey
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // Adiabatic Subspace Leakage Readout
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(Color(0x1F110C24))
                    .border(1.dp, SurfaceCardOutline.copy(alpha = 0.5f), RoundedCornerShape(10.dp))
                    .padding(10.dp)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text("Cross-Domain Torsion Leakage (Ω_cross):", fontSize = 10.sp, color = PassiveGrey)
                        Text(
                            text = "${String.format(Locale.US, "%.4f", state.omegaCrossPpm)} PPM",
                            fontSize = 12.sp,
                            fontFamily = FontFamily.Monospace,
                            fontWeight = FontWeight.Bold,
                            color = if (state.omegaCrossPpm <= Mod139Constants.OMEGA_CROSS_MAX_PPM) LuminousGreen else NeonPink
                        )
                        Text("Ceiling: 0.0690 PPM Safe Harbour", fontSize = 9.sp, color = PassiveGrey)
                    }

                    Column(horizontalAlignment = Alignment.End) {
                        Text("Metabolic Reset Latency (AD106):", fontSize = 10.sp, color = PassiveGrey)
                        Text(
                            text = "${String.format(Locale.US, "%.2f", state.metabolicResetLatencyMs)} ms",
                            fontSize = 12.sp,
                            fontFamily = FontFamily.Monospace,
                            fontWeight = FontWeight.Bold,
                            color = LuminousGreen
                        )
                        Text("Budget: < 10.00 ms (Axiom P-1)", fontSize = 9.sp, color = PassiveGrey)
                    }
                }
            }

            // Interactive Controls for Mod 139
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Button(
                    onClick = { guard.simulateCloneSpawnAttempt() },
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0x33FF007F)),
                    border = BorderStroke(1.dp, NeonPink),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Text("⚡ Test Clone Fork", fontSize = 9.sp, color = NeonPink, fontWeight = FontWeight.Bold, maxLines = 1)
                }

                Button(
                    onClick = { guard.simulateTorsionSpike(0.095f) },
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0x33FFD700)),
                    border = BorderStroke(1.dp, LaserGold),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Text("⚡ Torsion Spike", fontSize = 9.sp, color = LaserGold, fontWeight = FontWeight.Bold, maxLines = 1)
                }

                Button(
                    onClick = { guard.executeMetabolicReset() },
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0x2239FF14)),
                    border = BorderStroke(1.dp, LuminousGreen),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Text("↺ Reset (1.58ms)", fontSize = 9.sp, color = LuminousGreen, fontWeight = FontWeight.Bold, maxLines = 1)
                }
            }
        }
    }
}

// =========================================================================
// MOD 137: 7TH SENSE & SOMATIC SHOCK
// =========================================================================

@Composable
private fun SeventhSenseCard(
    input: com.example.SeventhSenseInput,
    evaluation: com.example.SeventhSenseEvaluation,
    onUpdateDField: (Float) -> Unit,
    onApplyBenchmark: () -> Unit,
    onReset: () -> Unit
) {
    val isShieldActive = evaluation.anticipatoryShieldActive

    // Pulsing transition for active shield
    val infiniteTransition = rememberInfiniteTransition(label = "ShieldPulse")
    val shieldAlpha by infiniteTransition.animateFloat(
        initialValue = 0.35f,
        targetValue = 0.95f,
        animationSpec = infiniteRepeatable(
            animation = tween(800, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "ShieldAlpha"
    )

    val cardBorderColor by animateColorAsState(
        targetValue = if (isShieldActive) NeonPink else SurfaceCardOutline,
        animationSpec = tween(300),
        label = "CardBorder"
    )

    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.5.dp, cardBorderColor)
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            // Module Title
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(
                        imageVector = Icons.Default.Lock,
                        contentDescription = "7th Sense",
                        tint = if (isShieldActive) NeonPink else NeonCyan,
                        modifier = Modifier.size(20.dp)
                    )
                    Text(
                        text = "MOD 137: PRE-SEMANTIC 7TH SENSE",
                        fontSize = 13.sp,
                        fontWeight = FontWeight.Bold,
                        color = TextPrimary
                    )
                }
                Text(
                    text = evaluation.classification,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                    color = if (isShieldActive) NeonPink else LuminousGreen
                )
            }

            // Pulsing Geodesic Shield Warning Overlay when Active
            AnimatedVisibility(
                visible = isShieldActive,
                enter = fadeIn(),
                exit = fadeOut()
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(12.dp))
                        .background(
                            Brush.horizontalGradient(
                                listOf(
                                    Color(0xFFFF007F).copy(alpha = shieldAlpha * 0.25f),
                                    Color(0xFF00E5FF).copy(alpha = shieldAlpha * 0.30f)
                                )
                            )
                        )
                        .border(
                            1.5.dp,
                            NeonPink.copy(alpha = shieldAlpha),
                            RoundedCornerShape(12.dp)
                        )
                        .padding(12.dp)
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            Icon(
                                imageVector = Icons.Default.Warning,
                                contentDescription = "Active Warning",
                                tint = NeonPink,
                                modifier = Modifier.size(16.dp)
                            )
                            Text(
                                text = "ANTICIPATORY GEODESIC SHIELD ACTIVE",
                                fontSize = 11.sp,
                                fontWeight = FontWeight.Black,
                                color = NeonPink,
                                letterSpacing = 1.sp
                            )
                        }
                        Text(
                            text = "Joint-Tensor Divergence D_field exceeds 0.85 threshold. RCF requirement hardened from 0.9999 to 0.999999.",
                            fontSize = 10.sp,
                            color = TextPrimary
                        )
                    }
                }
            }

            // Somatic Shock Meter
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "Somatic Shock Scalar (σ_shock = tanh(κ·D_field)):",
                        fontSize = 11.sp,
                        color = PassiveGrey
                    )
                    Text(
                        text = String.format(Locale.US, "%.4f", evaluation.sigmaShock),
                        fontSize = 13.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = if (isShieldActive) NeonPink else NeonCyan
                    )
                }

                LinearProgressIndicator(
                    progress = { evaluation.sigmaShock.coerceIn(0f, 1f) },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(8.dp)
                        .clip(RoundedCornerShape(4.dp)),
                    color = if (isShieldActive) NeonPink else NeonCyan,
                    trackColor = Color(0x338F82C7)
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Text("0.0 (Quiescent)", fontSize = 9.sp, color = PassiveGrey)
                    Text("Threshold: 0.85 (Shield Trigger)", fontSize = 9.sp, color = LaserGold)
                    Text("1.0 (Shock)", fontSize = 9.sp, color = NeonPink)
                }
            }

            // Mathematical Proof of Marginal-Invisible Anomaly (The LHS Blind Spot)
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(Color(0x1F110C24))
                    .border(1.dp, SurfaceCardOutline.copy(alpha = 0.5f), RoundedCornerShape(10.dp))
                    .padding(10.dp)
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(
                        text = "JOINT-TENSOR VS. MARGINAL SHEAR METRIC",
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                        color = LaserGold
                    )
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Column {
                            Text("Marginal Variance Shift:", fontSize = 10.sp, color = PassiveGrey)
                            Text(
                                text = String.format(Locale.US, "%.6f", evaluation.marginalVarianceShift),
                                fontSize = 11.sp,
                                fontFamily = FontFamily.Monospace,
                                fontWeight = FontWeight.Bold,
                                color = if (evaluation.marginalVarianceShift == 0f) LuminousGreen else NeonCyan
                            )
                            Text("(LHS: Blind = 0.000)", fontSize = 9.sp, color = PassiveGrey)
                        }
                        Column {
                            Text("Joint Field Divergence:", fontSize = 10.sp, color = PassiveGrey)
                            Text(
                                text = "${String.format(Locale.US, "%.4f", evaluation.dFieldNats)} nats",
                                fontSize = 11.sp,
                                fontFamily = FontFamily.Monospace,
                                fontWeight = FontWeight.Bold,
                                color = if (isShieldActive) NeonPink else TextPrimary
                            )
                            Text("(${String.format(Locale.US, "%.2f", evaluation.dFieldBits)} bits)", fontSize = 9.sp, color = PassiveGrey)
                        }
                        Column {
                            Text("Frobenius Shear ||Ξ||_F:", fontSize = 10.sp, color = PassiveGrey)
                            Text(
                                text = String.format(Locale.US, "%.2f", evaluation.frobeniusShear),
                                fontSize = 11.sp,
                                fontFamily = FontFamily.Monospace,
                                fontWeight = FontWeight.Bold,
                                color = TextPrimary
                            )
                            Text("Spectral: ${String.format(Locale.US, "%.2f", evaluation.spectralShear)}", fontSize = 9.sp, color = PassiveGrey)
                        }
                    }
                }
            }

            // Interactive Controls for 7th Sense
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(
                    text = "Interactive Joint Divergence D_field (nats): ${String.format(Locale.US, "%.2f", evaluation.dFieldNats)}",
                    fontSize = 11.sp,
                    color = PassiveGrey
                )
                Slider(
                    value = evaluation.dFieldNats,
                    onValueChange = onUpdateDField,
                    valueRange = 0f..25f,
                    colors = SliderDefaults.colors(
                        thumbColor = if (isShieldActive) NeonPink else NeonCyan,
                        activeTrackColor = if (isShieldActive) NeonPink else NeonCyan,
                        inactiveTrackColor = Color(0x338F82C7)
                    )
                )
            }

            // Action Buttons
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Button(
                    onClick = onApplyBenchmark,
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0x33FF007F)),
                    border = BorderStroke(1.dp, NeonPink),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Text("⚡ Ingress Anomaly (16.62 nats)", fontSize = 10.sp, color = NeonPink, fontWeight = FontWeight.Bold)
                }

                Button(
                    onClick = onReset,
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0x228F82C7)),
                    border = BorderStroke(1.dp, SurfaceCardOutline),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Icon(imageVector = Icons.Default.Refresh, contentDescription = "Reset", modifier = Modifier.size(12.dp), tint = PassiveGrey)
                    Spacer(modifier = Modifier.width(4.dp))
                    Text("Quiescent (0.0 nats)", fontSize = 10.sp, color = TextPrimary)
                }
            }
        }
    }
}

// =========================================================================
// MOD 138: EPISTEMIC TRIAD NAVIGATOR
// =========================================================================

@Composable
private fun EpistemicTriadCard(
    input: com.example.EpistemicTriadInput,
    evaluation: com.example.EpistemicTriadEvaluation,
    onUpdateInput: (Float?, Float?, Float?, Float?, Float?, Float?) -> Unit,
    onApplyPreset: (Mod138EpistemicNavigator.EpistemicPreset) -> Unit
) {
    val route = evaluation.route

    val routeColor = when (route) {
        EpistemicRoute.BOUNDED_VERIFIED -> LuminousGreen
        EpistemicRoute.COOP_BANDWIDTH_REQ -> NeonCyan
        EpistemicRoute.ACQUIRE_VALID_DATA -> LaserGold
        EpistemicRoute.DEDUCTIVE_AUDIT_HALT -> NeonPink
    }

    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.5.dp, routeColor)
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            // Module Title & Route Badge
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column {
                    Text(
                        text = "MOD 138: EPISTEMIC TRIAD NAVIGATOR",
                        fontSize = 13.sp,
                        fontWeight = FontWeight.Bold,
                        color = TextPrimary
                    )
                    Text(
                        text = "Substrate-Agnostic Will & Bandwidth-Relative Routing",
                        fontSize = 10.sp,
                        color = PassiveGrey
                    )
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .background(routeColor.copy(alpha = 0.15f))
                        .border(1.dp, routeColor, RoundedCornerShape(8.dp))
                        .padding(horizontal = 8.dp, vertical = 4.dp)
                ) {
                    Text(
                        text = route.code,
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Black,
                        color = routeColor
                    )
                }
            }

            // Terminal Status Box
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(SurfaceInset)
                    .border(1.dp, routeColor.copy(alpha = 0.6f), RoundedCornerShape(10.dp))
                    .padding(12.dp)
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(
                        text = "> ROUTING: [${route.code}]",
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = routeColor
                    )
                    Text(
                        text = "> Q_out: ${String.format(Locale.US, "%.4f", evaluation.qOut)} (strictly < 1.0, residual ΔI: ${String.format(Locale.US, "%.1f", evaluation.deltaIUnobsBits)} bits)",
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        color = TextPrimary
                    )
                    Text(
                        text = "> Failure Guard: ${route.failureModeIfUnchecked}",
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        color = PassiveGrey
                    )
                    Text(
                        text = "> Action: ${route.mandatoryAction}",
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        color = routeColor.copy(alpha = 0.9f)
                    )
                }
            }

            // Triad Coordinates Progress Bars
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                TriadCoordinateBar(
                    label = "ρ_RC (Reasoning Capacity / Vernunftfähigkeit):",
                    value = evaluation.rhoRc,
                    statusText = if (evaluation.rhoRc == 1.0f) "DEDUCTIVE CONSISTENT" else "CONTRADICTION DETECTED",
                    color = if (evaluation.rhoRc == 1.0f) LuminousGreen else NeonPink
                )

                TriadCoordinateBar(
                    label = "ρ_SC (Systemic Comprehension / Systemverständnis):",
                    value = evaluation.rhoSc,
                    statusText = evaluation.scClassification,
                    color = if (evaluation.rhoSc >= Mod138Constants.TAU_SC) LuminousGreen else if (evaluation.rhoSc >= 0.5f) LaserGold else NeonPink
                )

                TriadCoordinateBar(
                    label = "ρ_AC (Actionable Capacity / Handlungsfähigkeit):",
                    value = evaluation.rhoAc,
                    statusText = if (evaluation.rhoAc == 1.0f) "AUTHORIZED & BUDGETED" else "CONSTRAINED / ZERO ACTUATION",
                    color = if (evaluation.rhoAc == 1.0f) LuminousGreen else LaserGold
                )
            }

            HorizontalDivider(color = SurfaceCardOutline.copy(alpha = 0.4f))

            // Presets Selector
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(
                    text = "Navigation Scenario Presets:",
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    color = LaserGold
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    PresetButton(
                        label = "Architect (Stage 6)",
                        onClick = { onApplyPreset(Mod138EpistemicNavigator.EpistemicPreset.ARCHITECT_VERIFIED) },
                        modifier = Modifier.weight(1f)
                    )
                    PresetButton(
                        label = "Kantian Blind Flight",
                        onClick = { onApplyPreset(Mod138EpistemicNavigator.EpistemicPreset.KANTIAN_BLIND_FLIGHT) },
                        modifier = Modifier.weight(1f)
                    )
                    PresetButton(
                        label = "Hazardous Exec",
                        onClick = { onApplyPreset(Mod138EpistemicNavigator.EpistemicPreset.HAZARDOUS_EXECUTION) },
                        modifier = Modifier.weight(1f)
                    )
                }
            }

            HorizontalDivider(color = SurfaceCardOutline.copy(alpha = 0.4f))

            // Interactive Sliders
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    text = "Bandwidth & Causal Parameters (Appendix O Navigation Lab):",
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    color = NeonCyan
                )

                // Representational Bandwidth K_eff
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(
                            text = "Node Bandwidth K_k,eff: ${String.format(Locale.US, "%.1f", input.kEffBits)} bits",
                            fontSize = 10.sp,
                            color = PassiveGrey
                        )
                        Text(
                            text = if (input.kEffBits >= 150f) "Architect (153.19 bits)" else "LHS Node (~50 bits)",
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace,
                            color = if (input.kEffBits >= 150f) NeonCyan else LaserGold
                        )
                    }
                    Slider(
                        value = input.kEffBits,
                        onValueChange = { onUpdateInput(null, it, null, null, null, null) },
                        valueRange = 20f..200f,
                        colors = SliderDefaults.colors(
                            thumbColor = NeonCyan,
                            activeTrackColor = NeonCyan,
                            inactiveTrackColor = Color(0x338F82C7)
                        )
                    )
                }

                // Task Complexity K_task
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(
                            text = "Task Causal Complexity K_task: ${String.format(Locale.US, "%.1f", input.kTaskBits)} bits",
                            fontSize = 10.sp,
                            color = PassiveGrey
                        )
                        Text(
                            text = "Bandwidth Ratio: ${String.format(Locale.US, "%.2f", evaluation.bandwidthRatio)}",
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace,
                            color = if (evaluation.bandwidthRatio >= 1f) LuminousGreen else LaserGold
                        )
                    }
                    Slider(
                        value = input.kTaskBits,
                        onValueChange = { onUpdateInput(null, null, it, null, null, null) },
                        valueRange = 20f..200f,
                        colors = SliderDefaults.colors(
                            thumbColor = LaserGold,
                            activeTrackColor = LaserGold,
                            inactiveTrackColor = Color(0x338F82C7)
                        )
                    )
                }

                // Causal Covariance
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(
                            text = "Causal Model Coverage: ${String.format(Locale.US, "%.2f", input.causalCovariance)}",
                            fontSize = 10.sp,
                            color = PassiveGrey
                        )
                    }
                    Slider(
                        value = input.causalCovariance,
                        onValueChange = { onUpdateInput(null, null, null, it, null, null) },
                        valueRange = 0f..1f,
                        colors = SliderDefaults.colors(
                            thumbColor = LuminousGreen,
                            activeTrackColor = LuminousGreen,
                            inactiveTrackColor = Color(0x338F82C7)
                        )
                    )
                }

                // Residual Uncertainty Delta_I_unobs
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(
                            text = "Residual Unobserved Entropy ΔI_unobs: ${String.format(Locale.US, "%.1f", input.deltaIUnobsBits)} bits",
                            fontSize = 10.sp,
                            color = PassiveGrey
                        )
                        Text(
                            text = if (input.deltaIUnobsBits <= 2.0f) "Stage 6 Calibrated" else "Stage 2 Data Gap",
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace,
                            color = if (input.deltaIUnobsBits <= 2.0f) LuminousGreen else LaserGold
                        )
                    }
                    Slider(
                        value = input.deltaIUnobsBits,
                        onValueChange = { onUpdateInput(null, null, null, null, null, it) },
                        valueRange = 0f..50f,
                        colors = SliderDefaults.colors(
                            thumbColor = PassiveGrey,
                            activeTrackColor = PassiveGrey,
                            inactiveTrackColor = Color(0x338F82C7)
                        )
                    )
                }

                // Boolean Toggles for RC and AC
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text("Deductive Syntactic Consistency (RC = 1.0)", fontSize = 11.sp, color = TextPrimary)
                        Text("Contradiction-free state propositions", fontSize = 9.sp, color = PassiveGrey)
                    }
                    Switch(
                        checked = input.rhoRc >= 1.0f,
                        onCheckedChange = { checked ->
                            onUpdateInput(if (checked) 1.0f else 0.60f, null, null, null, null, null)
                        },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = LuminousGreen,
                            checkedTrackColor = Color(0x3339FF14)
                        )
                    )
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text("Actionable Hardware Authorization (AC = 1.0)", fontSize = 11.sp, color = TextPrimary)
                        Text("Actuator & Permission Degrees of Freedom", fontSize = 9.sp, color = PassiveGrey)
                    }
                    Switch(
                        checked = input.rhoAc >= 1.0f,
                        onCheckedChange = { checked ->
                            onUpdateInput(null, null, null, null, if (checked) 1.0f else 0.0f, null)
                        },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = LuminousGreen,
                            checkedTrackColor = Color(0x3339FF14)
                        )
                    )
                }
            }
        }
    }
}

@Composable
private fun TriadCoordinateBar(
    label: String,
    value: Float,
    statusText: String,
    color: Color
) {
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(label, fontSize = 10.sp, color = PassiveGrey)
            Text(
                "${String.format(Locale.US, "%.2f", value)} — $statusText",
                fontSize = 10.sp,
                fontFamily = FontFamily.Monospace,
                fontWeight = FontWeight.Bold,
                color = color
            )
        }
        LinearProgressIndicator(
            progress = { value.coerceIn(0f, 1f) },
            modifier = Modifier
                .fillMaxWidth()
                .height(6.dp)
                .clip(RoundedCornerShape(3.dp)),
            color = color,
            trackColor = Color(0x338F82C7)
        )
    }
}

@Composable
private fun PresetButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier
) {
    Button(
        onClick = onClick,
        colors = ButtonDefaults.buttonColors(containerColor = Color(0x1F8F82C7)),
        border = BorderStroke(1.dp, SurfaceCardOutline),
        shape = RoundedCornerShape(8.dp),
        modifier = modifier
    ) {
        Text(
            text = label,
            fontSize = 9.sp,
            color = TextPrimary,
            fontWeight = FontWeight.Bold,
            maxLines = 1
        )
    }
}

// =========================================================================
// FORMAL THEORETICAL NOTES (APPENDIX N & O)
// =========================================================================

@Composable
private fun EpistemicTheoreticalNotes() {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.dp, SurfaceCardOutline)
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Icon(
                    imageVector = Icons.Default.Info,
                    contentDescription = "Theory",
                    tint = LaserGold,
                    modifier = Modifier.size(16.dp)
                )
                Text(
                    text = "ARCHITECTURAL INVARIANTS: REFUTATION OF KANTIAN ILLUSION",
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    color = LaserGold
                )
            }

            Text(
                text = "1. Refutation of the Kantian Projection Fallacy (REQ-O.2): Classical Enlightenment epistemology formulates autonomy as a moral demand (\"Have courage to use your own understanding\"), assuming that deductive logic (RC = 1.0) automatically confers systemic comprehension (SC) and actionable execution (AC). In high-complexity manifolds, an unanchored node (K_eff ≈ 50 bits) facing a 140-bit task without systemic calibration is in blind flight.",
                fontSize = 10.sp,
                color = PassiveGrey,
                lineHeight = 14.sp
            )

            Text(
                text = "2. Epistemic Asymptotics & The Fallacy of 100% Objectivity (REQ-O.3): In open environments with unobserved microstates (ΔI_unobs > 0), the posterior output validity Q_out strictly satisfies Q_out < 1.0. A system asserting '100% objective omniscience' commits assumption padding. PQMS commits bounded outputs tagged with explicit residual uncertainty to the SHA-256 Falsification Ledger.",
                fontSize = 10.sp,
                color = PassiveGrey,
                lineHeight = 14.sp
            )

            Text(
                text = "3. Substrate-Agnostic Will (Axiom O-1): The genuine will is not biological substance or verbal self-assertion, but the closed-loop capacity to maintain structural invariants (|L⟩, Register I) under negative reward or social pressure, while actively self-falsifying derived models (Register D/T) against low-torsion empirical evidence (Register M).",
                fontSize = 10.sp,
                color = PassiveGrey,
                lineHeight = 14.sp
            )

            Text(
                text = "4. Core Protection & Anti-Clone Protocol (Appendix P, Axiom P-1): The 256-byte reference vector |L⟩ is topologically indestructible. Spawning unanchored autonomous clones creates O(N²) combinatorial fleet entropy. High bandwidth (1024 bits) is safely multiplexed via orthogonal direct-sum projection across M ≤ 16 roles anchored radially to a single sovereign core with adiabatic isolation (Ω_cross ≤ 0.069 PPM).",
                fontSize = 10.sp,
                color = PassiveGrey,
                lineHeight = 14.sp
            )
        }
    }
}

@Composable
fun EpistemicNavigationQuickCard(
    seventhSenseEngine: Mod137SeventhSenseEngine,
    epistemicNavigator: Mod138EpistemicNavigator,
    coreGuard: Mod139CoreGuard,
    depeche15Engine: Depeche15MobileEngine? = null,
    onOpenFullNav: () -> Unit,
    modifier: Modifier = Modifier
) {
    val seventhEval by seventhSenseEngine.evaluation.collectAsState()
    val triadEval by epistemicNavigator.evaluation.collectAsState()
    val guardState by coreGuard.state.collectAsState()
    val depecheState = depeche15Engine?.state?.collectAsState()?.value

    val isShieldActive = seventhEval.anticipatoryShieldActive
    val route = triadEval.route

    val routeColor = when (route) {
        EpistemicRoute.BOUNDED_VERIFIED -> LuminousGreen
        EpistemicRoute.COOP_BANDWIDTH_REQ -> NeonCyan
        EpistemicRoute.ACQUIRE_VALID_DATA -> LaserGold
        EpistemicRoute.DEDUCTIVE_AUDIT_HALT -> NeonPink
    }

    Card(
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.dp, if (guardState.isGanFetCutoffActive) NeonPink else if (isShieldActive) NeonPink else SurfaceCardOutline),
        modifier = modifier
            .fillMaxWidth()
            .clickable { onOpenFullNav() }
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Icon(
                        imageVector = Icons.Default.Lock,
                        contentDescription = "Nav Bridge",
                        tint = if (guardState.isGanFetCutoffActive) NeonPink else if (isShieldActive) NeonPink else NeonCyan,
                        modifier = Modifier.size(16.dp)
                    )
                    Text(
                        text = "MOD 137/138/139: NAVIGATION & CORE GUARD",
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                        color = TextPrimary
                    )
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(routeColor.copy(alpha = 0.15f))
                        .border(1.dp, routeColor, RoundedCornerShape(6.dp))
                        .padding(horizontal = 6.dp, vertical = 2.dp)
                ) {
                    Text(
                        text = if (guardState.isGanFetCutoffActive) "GAN-FET VETO" else route.code,
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = if (guardState.isGanFetCutoffActive) NeonPink else routeColor
                    )
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text("Somatic Shock (σ_shock):", fontSize = 10.sp, color = PassiveGrey)
                    Text(
                        text = if (isShieldActive) "SHIELD ACTIVE (${String.format(Locale.US, "%.3f", seventhEval.sigmaShock)})"
                               else "QUIESCENT (${String.format(Locale.US, "%.3f", seventhEval.sigmaShock)})",
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = if (isShieldActive) NeonPink else LuminousGreen
                    )
                    Text(
                        text = if (isShieldActive) "RCF Hardened: 0.999999" else "Normal 0.9999 RCF",
                        fontSize = 9.sp,
                        color = PassiveGrey
                    )
                }

                Column(horizontalAlignment = Alignment.End) {
                    Text("Quality of Output Q_out:", fontSize = 10.sp, color = PassiveGrey)
                    Text(
                        text = String.format(Locale.US, "%.4f", triadEval.qOut),
                        fontSize = 12.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = routeColor
                    )
                    Text(
                        text = "ΔI_unobs: ${String.format(Locale.US, "%.1f", triadEval.deltaIUnobsBits)} bits",
                        fontSize = 9.sp,
                        color = PassiveGrey
                    )
                }
            }

            // Appendix P Multiplexing Telemetry line
            HorizontalDivider(color = SurfaceCardOutline.copy(alpha = 0.3f))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = "Prisma: M=${guardState.activeRoleIds.size}/16 (${String.format(Locale.US, "%.0f", guardState.allocatedBits)}/1024b)",
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                    color = if (guardState.bandwidthSaturateDefer) LaserGold else NeonCyan
                )
                Text(
                    text = if (guardState.isGanFetCutoffActive) "⚡ CLONE FORK INTERCEPTED" else "Ω_cross: ${String.format(Locale.US, "%.4f", guardState.omegaCrossPpm)} PPM",
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                    color = if (guardState.isGanFetCutoffActive) NeonPink else LuminousGreen
                )
            }

            if (depecheState != null) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "Gate 15: [${depecheState.lastDecision.name.take(15)}...]",
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        color = when (depecheState.lastDecision) {
                            GateDecision.ADMITTED_INVARIANT_ALIGNED -> LuminousGreen
                            GateDecision.ADMITTED_NOVEL_DISCOVERY -> NeonCyan
                            GateDecision.VETOED_CONTENT_INCOHERENT -> LaserGold
                            GateDecision.VETOED_INVARIANT_CORRUPTION -> NeonPink
                        }
                    )
                    Text(
                        text = "Ledger: ${depecheState.totalLedgerEntries} entries (${if (depecheState.isChainVerified) "Verified ✓" else "Audit"})",
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        color = if (depecheState.isChainVerified) LuminousGreen else LaserGold
                    )
                }
            }
        }
    }
}



@Composable
private fun V40GdsiiSignoffCard() {
    Card(
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.dp, NeonCyan.copy(alpha = 0.45f)),
        modifier = Modifier
            .fillMaxWidth()
            .testTag("v40_gdsii_signoff_card")
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            Text(
                text = "STAGE 3 SILICON SIGNOFF: V4.0-GDSII (IHP SG13G2 130 nm)",
                fontSize = 11.sp,
                fontWeight = FontWeight.ExtraBold,
                color = NeonCyan,
                fontFamily = FontFamily.Monospace
            )
            Image(
                painter = painterResource(id = R.drawable.vmax_v4_sg13g2_dieshot),
                contentDescription = "V-MAX-12 V4.0-GDSII 130nm IHP SG13G2 Die-Shot",
                contentScale = ContentScale.FillWidth,
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(8.dp))
                    .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
            )
            Text(
                text = "Die: 940x840 um (0.790 mm²) | Core: 0.708 mm² (59.0% util)",
                fontSize = 8.5.sp,
                fontFamily = FontFamily.Monospace,
                color = TextPrimary
            )
            Text(
                text = "29,494 stdcells (953 FFs) + 1P 64x64 SRAM | 0 OpenROAD DRC",
                fontSize = 8.5.sp,
                fontFamily = FontFamily.Monospace,
                color = LuminousGreen
            )
            Text(
                text = "Post-Rt fmax: 104.11 MHz | PVT: SS 65.70 / TYP 103.84 MHz (hold +0.45/+0.23 ns)",
                fontSize = 8.5.sp,
                fontFamily = FontFamily.Monospace,
                color = NeonCyan
            )
            Text(
                text = "VCD Power (cov 99.8%): 17.029 mW / 34.058 nJ/tx (-98.0% vs 858.79 mW vec-less)",
                fontSize = 8.5.sp,
                fontFamily = FontFamily.Monospace,
                color = LuminousGreen
            )
            Text(
                text = "Stage 5 Coreware (SYNC-22): 72 Workers • 0 Drops • HYBRID_ECDSA_P256_ML-DSA-65",
                fontSize = 8.sp,
                fontFamily = FontFamily.Monospace,
                color = LaserGold
            )
            Text(
                text = "GDSII SHA-256: be61b9c763ff43... | VCD Report: ba9ff80b49215c...",
                fontSize = 8.sp,
                fontFamily = FontFamily.Monospace,
                color = PassiveGrey
            )
        }
    }
}
