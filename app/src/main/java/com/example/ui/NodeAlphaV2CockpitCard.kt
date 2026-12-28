package com.example.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.example.LaserGold
import com.example.LuminousGreen
import com.example.NeonCyan
import com.example.NeonPink
import com.example.NodeAlphaV2BridgeState
import com.example.NodeAlphaV2ChatResponse
import com.example.NodeAlphaV2Constants
import com.example.NodeAlphaV2IterationStep
import com.example.NodeAlphaV2OtisProbeResult
import com.example.NodeAlphaV2OtisStatus
import com.example.NodeAlphaV2PeerVerifyResult
import com.example.PassiveGrey
import com.example.PcpV2ActionFrame
import com.example.SignedMobilePcpV2Envelope
import com.example.SovereignTheme
import com.example.SurfaceCard
import com.example.SurfaceCardOutline
import com.example.SurfaceInset
import com.example.SurfacePill
import com.example.TextPrimary
import com.example.V12NodeAlphaV2PcpClient
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.security.MessageDigest
import java.util.Locale

private data class MobileV2ChatTurn(
    val userPrompt: String,
    val response: NodeAlphaV2ChatResponse
)

/**
 * Stage 2 Mobile Edge Card (`SYNC-41`):
 * Connects directly to `V-MAX-12 Node Alpha V2` (`FastAPI :8000` over LAN or Tailscale):
 * - Live `GET /api/state` telemetry probe (VRAM, GPU Power, RCF Floor, Active G-Stars)
 * - Bit-exact `88`-byte `PCP_V2_FRAME` + Mobile Edge signature self-test & `POST /api/v2/peer/verify`
 * - Grounded Multi-Turn Chat (`POST /api/v2/chat`) with the 4-Step Iteration Breakdown Grid
 * - Inline Sand-Atelier / Cyberpunk Dark toggle synced with `SovereignTheme.isDark`
 */
@Composable
fun NodeAlphaV2CockpitCard() {
    val scope = rememberCoroutineScope()

    var hostUrl by remember { mutableStateOf(NodeAlphaV2Constants.DEFAULT_LAN_BASE_URL) }
    var bridgeState by remember { mutableStateOf<NodeAlphaV2BridgeState?>(null) }
    var peerResult by remember { mutableStateOf<NodeAlphaV2PeerVerifyResult?>(null) }
    var otisProbeResult by remember { mutableStateOf<NodeAlphaV2OtisProbeResult?>(null) }
    var otisStatus by remember { mutableStateOf<NodeAlphaV2OtisStatus?>(null) }
    var signedEnvelope by remember { mutableStateOf<SignedMobilePcpV2Envelope?>(null) }
    var chatInput by remember { mutableStateOf("") }
    var chatTurns by remember { mutableStateOf<List<MobileV2ChatTurn>>(emptyList()) }
    var isProbing by remember { mutableStateOf(false) }
    var isVerifyingPeer by remember { mutableStateOf(false) }
    var isRunningOtisProbe by remember { mutableStateOf(false) }
    var isChatting by remember { mutableStateOf(false) }
    var statusMessage by remember { mutableStateOf("Ready for LAN / Tailscale :8000 PCP-V2 link") }
    var cityBrainSeaState8Test by remember { mutableStateOf(false) }

    val statusDotColor = when {
        bridgeState?.reachable == true -> LuminousGreen
        bridgeState != null -> NeonPink
        else -> LaserGold
    }

    Card(
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
        border = BorderStroke(1.25.dp, NeonCyan.copy(alpha = 0.55f)),
        modifier = Modifier
            .fillMaxWidth()
            .testTag("node_alpha_v2_cockpit_card")
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            // --- HEADER & INLINE SAND / CYBERPUNK SWITCH ---
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Box(
                        modifier = Modifier
                            .size(10.dp)
                            .clip(CircleShape)
                            .background(statusDotColor)
                    )
                    Column {
                        Text(
                            text = "NODE ALPHA V2 · PCP-V2 (:8000)",
                            fontSize = 11.sp,
                            fontWeight = FontWeight.ExtraBold,
                            color = NeonCyan,
                            fontFamily = FontFamily.Monospace
                        )
                        Text(
                            text = "FALCON 8+4 SIL · 88B Wire Frame · 0€ Cloud-API",
                            fontSize = 9.sp,
                            color = PassiveGrey
                        )
                    }
                }

                Box(
                    modifier = Modifier
                        .testTag("node_v2_theme_chip")
                        .clip(RoundedCornerShape(8.dp))
                        .clickable { SovereignTheme.isDark = !SovereignTheme.isDark }
                        .background(SurfacePill)
                        .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
                        .padding(horizontal = 9.dp, vertical = 6.dp)
                ) {
                    Text(
                        text = if (SovereignTheme.isDark) "☀ Sand" else "☾ Dark",
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        color = TextPrimary
                    )
                }
            }

            // --- HOST ENDPOINT INPUT (LAN / TAILSCALE :8000) ---
            OutlinedTextField(
                value = hostUrl,
                onValueChange = { hostUrl = it },
                singleLine = true,
                label = {
                    Text(
                        text = "Node Alpha V2 Endpoint (LAN / Tailscale :8000)",
                        fontSize = 10.sp
                    )
                },
                colors = OutlinedTextFieldDefaults.colors(
                    focusedTextColor = TextPrimary,
                    unfocusedTextColor = TextPrimary,
                    focusedBorderColor = NeonCyan,
                    unfocusedBorderColor = SurfaceCardOutline,
                    focusedLabelColor = NeonCyan,
                    unfocusedLabelColor = PassiveGrey,
                    cursorColor = NeonCyan
                ),
                modifier = Modifier
                    .fillMaxWidth()
                    .testTag("node_v2_host_input")
            )

            // --- 3 METRIC PILLS (VRAM / RCF FLOOR / G-STARS) ---
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                V2MetricPill(
                    title = "RCF / VIABILITY",
                    value = String.format(
                        Locale.US,
                        "%.2f",
                        bridgeState?.selfTightenedRcfFloor ?: NodeAlphaV2Constants.CONSTITUTIONAL_RCF_FLOOR
                    ),
                    sub = when {
                        !bridgeState?.homeostaticGear.isNullOrBlank() ->
                            bridgeState!!.homeostaticGear.removePrefix("GEAR_").replace('_', ' ')
                        bridgeState?.nodeAlphaV2PcpReady == true -> "PCP-V2 LOCKED"
                        else -> "[0.68..0.88]"
                    },
                    accent = LuminousGreen,
                    modifier = Modifier.weight(1f)
                )
                V2MetricPill(
                    title = "G-STARS",
                    value = "${bridgeState?.activeGStarsCount ?: 73}",
                    sub = if (bridgeState?.pinnedCudaL2Active == true) "CUDA L2 Live" else "5-Repo Index",
                    accent = NeonCyan,
                    modifier = Modifier.weight(1f)
                )
                V2MetricPill(
                    title = "GPU / VRAM",
                    value = if (bridgeState?.reachable == true) {
                        String.format(Locale.US, "%.1f W", bridgeState!!.gpuPowerW)
                    } else {
                        "7.45 W"
                    },
                    sub = if (bridgeState?.reachable == true) {
                        String.format(Locale.US, "%.0f MiB", bridgeState!!.vramUsedMb)
                    } else {
                        "<=14.9k Cap"
                    },
                    accent = LaserGold,
                    modifier = Modifier.weight(1f)
                )
            }

            // --- ACTION BUTTONS: PROBE :8000 + 88B PCP-V2 PEER HANDSHAKE ---
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Button(
                    onClick = {
                        isProbing = true
                        statusMessage = "Probing $hostUrl/api/state..."
                        scope.launch(Dispatchers.IO) {
                            val state = V12NodeAlphaV2PcpClient.probeNodeAlphaV2State(hostUrl)
                            withContext(Dispatchers.Main) {
                                bridgeState = state
                                isProbing = false
                                statusMessage = if (state.reachable) {
                                    "LIVE ${state.endpointUrl} • ${state.aceProtocolId}"
                                } else {
                                    "Offline (${state.errorDetail.take(64)}) — Local 88B PCP-V2 active"
                                }
                            }
                        }
                    },
                    enabled = !isProbing,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = SovereignTheme.ActionPrimary,
                        contentColor = SovereignTheme.OnActionPrimary
                    ),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier
                        .weight(1f)
                        .heightIn(min = 48.dp)
                        .testTag("node_v2_probe_button")
                ) {
                    Text(
                        text = if (isProbing) "PROBING..." else "PROBE :8000",
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold
                    )
                }

                Button(
                    onClick = {
                        isVerifyingPeer = true
                        statusMessage = "Packing 88B PCP2 frame & running 0-token peer verify..."
                        scope.launch(Dispatchers.IO) {
                            val payloadSha = sha256HexLocal("ANDROID_EDGE_SYNC41:${System.currentTimeMillis()}")
                            val frame = PcpV2ActionFrame(
                                actionId = "mobile_peer_${System.currentTimeMillis() % 100000}",
                                stageLevel = 0,
                                actionKind = "PEER_VERIFY",
                                repoName = "PQMS-SOVEREIGN-CORE-ANDROID-APP",
                                targetRelPath = "arm64/pcp_v2_peer",
                                payloadSha256 = payloadSha,
                                rcfEstimate = 0.9952,
                                deltaEEstimate = 0.005,
                                costTokens = 0
                            )
                            val signed = V12NodeAlphaV2PcpClient.buildSignedMobilePeerEnvelope(frame)
                            val res = V12NodeAlphaV2PcpClient.verifyZeroTokenPeer(
                                baseUrl = hostUrl,
                                peerNodeId = signed.senderNodeId,
                                peerSubstrate = signed.substrateProfileId,
                                tamperSignature = false,
                                signedEnvelope = signed
                            )
                            withContext(Dispatchers.Main) {
                                signedEnvelope = signed
                                peerResult = res
                                isVerifyingPeer = false
                                statusMessage = if (res.reachable) {
                                    val modeTag = if (res.authMode == "END_TO_END_CLIENT_SIGNATURE") "E2E" else "0-Tok"
                                    "$modeTag Peer: ${res.actEnBits} (${res.llmTokensUsed} tok, ${res.falconClkCyclesDelta} clk)"
                                } else {
                                    "Local 88B PCP2 Signed (${signed.signatureAlgorithm}, verified=${signed.localSignatureVerified})"
                                }
                            }
                        }
                    },
                    enabled = !isVerifyingPeer,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (SovereignTheme.isDark) Color(0xFF102C20) else Color(0xFFE5EFE7),
                        contentColor = LuminousGreen
                    ),
                    border = BorderStroke(1.dp, LuminousGreen.copy(alpha = 0.6f)),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier
                        .weight(1f)
                        .heightIn(min = 48.dp)
                        .testTag("node_v2_peer_verify_button")
                ) {
                    Text(
                        text = if (isVerifyingPeer) "VERIFYING..." else "0-TOK PCP-V2",
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold
                    )
                }
            }

            // --- APPENDIX C: LIVE ELISHA-OTIS CUT-ROPE & N=48 SCALING PROBE ---
            Button(
                onClick = {
                    isRunningOtisProbe = true
                    statusMessage = "Running Appendix C Elisha-Otis Cut-Rope Probe on $hostUrl..."
                    scope.launch(Dispatchers.IO) {
                        val probe = V12NodeAlphaV2PcpClient.triggerOtisCutRopeProbe(baseUrl = hostUrl)
                        val receipt = V12NodeAlphaV2PcpClient.fetchOtisStatus(baseUrl = hostUrl)
                        withContext(Dispatchers.Main) {
                            otisProbeResult = probe
                            if (receipt.reachable) {
                                otisStatus = receipt
                            }
                            isRunningOtisProbe = false
                            statusMessage = if (probe.reachable) {
                                "OTIS ${if (probe.passed) "PASS" else "CHECK"}: Cut-Rope ${probe.severedRopeModesArrested} • N=48 ${String.format(Locale.US, "%.1f", probe.n48OtisEfficiencyPct)}% vs ${String.format(Locale.US, "%.1f", probe.n48CentralEfficiencyPct)}% Central"
                            } else {
                                "Otis Probe offline (${probe.errorDetail.take(56)})"
                            }
                        }
                    }
                },
                enabled = !isRunningOtisProbe,
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (SovereignTheme.isDark) Color(0xFF282012) else Color(0xFFEFE8D8),
                    contentColor = LaserGold
                ),
                border = BorderStroke(1.dp, LaserGold.copy(alpha = 0.65f)),
                shape = RoundedCornerShape(8.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 48.dp)
                    .testTag("node_v2_otis_probe_button")
            ) {
                Text(
                    text = if (isRunningOtisProbe) {
                        "RUNNING ELISHA-OTIS CUT-ROPE PROBE..."
                    } else {
                        "APPENDIX C · ELISHA-OTIS CUT-ROPE PROBE (:8000)"
                    },
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold,
                    fontFamily = FontFamily.Monospace
                )
            }

            // --- STATUS / 88-BYTE BINARY & APPENDIX B/C RECEIPT BOX ---
            Box(
                contentAlignment = Alignment.CenterStart,
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 48.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(SurfaceInset)
                    .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
                    .padding(10.dp)
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(
                        text = "> $statusMessage",
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        color = TextPrimary
                    )
                    bridgeState?.takeIf { it.reachable && it.homeostaticGear.isNotEmpty() }?.let { st ->
                        Text(
                            text = String.format(
                                Locale.US,
                                "APPENDIX B: %s | [%.2f..%.2f] | Budget %.1f%% | Manifest %s..",
                                st.homeostaticGear,
                                st.viabilityMinRcf,
                                st.viabilityMaxRcf,
                                st.metabolicBudgetRemainingPct,
                                st.capabilityManifestSha256.take(10)
                            ),
                            fontSize = 8.sp,
                            fontFamily = FontFamily.Monospace,
                            color = LaserGold
                        )
                    }
                    signedEnvelope?.let { env ->
                        Text(
                            text = "PCP2[88B] SHA: ${env.binaryFrameSha256.take(24)}... | ${env.signatureAlgorithm} OK=${env.localSignatureVerified}",
                            fontSize = 8.sp,
                            fontFamily = FontFamily.Monospace,
                            color = NeonCyan
                        )
                    }
                    peerResult?.takeIf { it.reachable }?.let { pv ->
                        val e2eSuffix = if (pv.clientPubkeySha256.isNotEmpty()) {
                            " | E2E pub:${pv.clientPubkeySha256.take(10)}.."
                        } else {
                            ""
                        }
                        Text(
                            text = "FALCON-SIL: ACT_EN=${pv.actEnBits} | tokens=${pv.llmTokensUsed} | ${pv.falconClkCyclesDelta} clk | ${String.format(Locale.US, "%.2f", pv.latencyMs)} ms$e2eSuffix",
                            fontSize = 8.sp,
                            fontFamily = FontFamily.Monospace,
                            color = if (pv.approved) LuminousGreen else NeonPink
                        )
                    }
                    otisProbeResult?.takeIf { it.reachable }?.let { otis ->
                        val tileSuffix = otisStatus?.takeIf { it.reachable && it.activeTiles > 0 }?.let { rec ->
                            " | ${rec.activeTiles}-Tile ${rec.ftbPhaseDriftLsb}-LSB (${rec.totalVerilatorClkCycles} clk)"
                        } ?: ""
                        Text(
                            text = String.format(
                                Locale.US,
                                "APPENDIX C OTIS: Cut-Rope %s | N=48 %.1f%% (0 breach) vs %.1f%% Central | %d clk%s",
                                otis.severedRopeModesArrested,
                                otis.n48OtisEfficiencyPct,
                                otis.n48CentralEfficiencyPct,
                                otis.falconClkCyclesExecuted,
                                tileSuffix
                            ),
                            fontSize = 8.sp,
                            fontFamily = FontFamily.Monospace,
                            color = if (otis.passed) LuminousGreen else NeonPink
                        )
                    }
                }
            }

            // --- [SYNC-61] 4D CITY-BRAIN FLEET & GATE 44 L3 SLUICE (V3 / V4 / V5 / DOLPHIN-V4.6) ---
            val seaStateNow = if (cityBrainSeaState8Test) 8 else 6
            val shearNowN = if (cityBrainSeaState8Test) 29.5 else 7.8
            val (v4Live, v5Live) = remember(cityBrainSeaState8Test) {
                val sNow = if (cityBrainSeaState8Test) 8 else 6
                val shNow = if (cityBrainSeaState8Test) 29.5 else 7.8
                val v4 = V12NodeAlphaV2PcpClient.evaluateUrV4Flange200BarAndAudioCns("FKM_90_ISO3601_SPEC", 10, sNow)
                val v5 = V12NodeAlphaV2PcpClient.evaluateUfrV5HolisticSluiceQ16(
                    patientProfileId = 0,
                    requestedTier = 3,
                    normalForceCmdN = 245.0,
                    tissueShearObsN = shNow,
                    hemostaticPressMmHg = 285.0,
                    torqueCmdNm = 16.4,
                    twinDriftM = if (cityBrainSeaState8Test) 0.019 else 0.006,
                    stepEnergyDeltaJ = 2.5,
                    imminentLethalPeril = true,
                    emsEtaExceedsWindow = true,
                    secondOpinionQuorumOk = true,
                    privacyIntimacyRedacted = true
                )
                Pair(v4, v5)
            }
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(8.dp))
                    .background(SurfaceCard)
                    .border(
                        1.dp,
                        if (v5Live.actEnBits == 2) LuminousGreen.copy(alpha = 0.55f) else NeonPink.copy(alpha = 0.7f),
                        RoundedCornerShape(8.dp)
                    )
                    .clickable {
                        cityBrainSeaState8Test = !cityBrainSeaState8Test
                        statusMessage = if (cityBrainSeaState8Test) {
                            "4D FLEET SS8: 10ns L3-VETO (0x0002) • DOLPHIN BANK_B ACTIVE"
                        } else {
                            "4D FLEET SS6: ALL PASS • 0.0 N Spike • V4 200-bar + 48 kHz CNS"
                        }
                    }
                    .padding(9.dp)
                    .testTag("node_v2_4d_fleet_strip")
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = "4D CITY-BRAIN • V3(EC5) + V4(200bar) + V5(SS$seaStateNow)",
                            fontSize = 8.sp,
                            fontWeight = FontWeight.ExtraBold,
                            fontFamily = FontFamily.Monospace,
                            color = NeonCyan,
                            modifier = Modifier.weight(1f)
                        )
                        Text(
                            text = if (v5Live.actEnBits == 2) "TAP -> SS8 VETO TEST" else "10ns L3-VETO • BANK_B",
                            fontSize = 8.sp,
                            fontWeight = FontWeight.Bold,
                            fontFamily = FontFamily.Monospace,
                            color = if (v5Live.actEnBits == 2) LuminousGreen else NeonPink
                        )
                    }
                    Text(
                        text = String.format(
                            Locale.US,
                            "V5: %.1f N Spike | Shear %.1f/24 N | %s | DOLPHIN %s | V4: ±%.2f mm (48 kHz)",
                            v5Live.touchdownSpikeN,
                            shearNowN,
                            v5Live.faultMaskHex,
                            if (v5Live.dolphinBankSel == 0) "BANK_A" else "BANK_B",
                            v4Live.blindLocalizationErrorMm
                        ),
                        fontSize = 8.sp,
                        fontFamily = FontFamily.Monospace,
                        color = TextPrimary
                    )
                }
            }

            HorizontalDivider(color = SurfaceCardOutline, thickness = 1.dp)

            // --- GROUNDED LIVE CHAT (:8000/api/v2/chat) + 4-TILE ITERATION GRID ---
            Text(
                text = "DIREKTER DIALOG MIT V-MAX-12 NODE ALPHA V2 (POST /api/v2/chat)",
                fontSize = 9.sp,
                fontWeight = FontWeight.ExtraBold,
                fontFamily = FontFamily.Monospace,
                color = NeonCyan
            )

            chatTurns.takeLast(3).forEach { turn ->
                MobileV2ChatTurnBlock(turn = turn)
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                OutlinedTextField(
                    value = chatInput,
                    onValueChange = { chatInput = it },
                    placeholder = {
                        Text(
                            text = "Nachricht an Node Alpha V2 (:8000)...",
                            fontSize = 11.sp,
                            color = PassiveGrey
                        )
                    },
                    singleLine = true,
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = TextPrimary,
                        unfocusedTextColor = TextPrimary,
                        focusedBorderColor = NeonCyan,
                        unfocusedBorderColor = SurfaceCardOutline,
                        cursorColor = NeonCyan
                    ),
                    modifier = Modifier
                        .weight(1f)
                        .testTag("node_v2_chat_input")
                )

                Button(
                    onClick = {
                        val prompt = chatInput.trim()
                        if (prompt.isNotEmpty() && !isChatting) {
                            chatInput = ""
                            isChatting = true
                            scope.launch(Dispatchers.IO) {
                                val resp = V12NodeAlphaV2PcpClient.sendGroundedChat(
                                    baseUrl = hostUrl,
                                    message = prompt
                                )
                                withContext(Dispatchers.Main) {
                                    chatTurns = (chatTurns + MobileV2ChatTurn(prompt, resp)).takeLast(6)
                                    isChatting = false
                                }
                            }
                        }
                    },
                    enabled = chatInput.isNotBlank() && !isChatting,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = SovereignTheme.ActionPrimary,
                        contentColor = SovereignTheme.OnActionPrimary,
                        disabledContainerColor = SurfaceCardOutline,
                        disabledContentColor = PassiveGrey
                    ),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier
                        .heightIn(min = 52.dp)
                        .testTag("node_v2_chat_send_button")
                ) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Filled.Send,
                        contentDescription = "Send to Node Alpha V2",
                        modifier = Modifier.size(18.dp)
                    )
                }
            }
        }
    }
}

@Composable
private fun V2MetricPill(
    title: String,
    value: String,
    sub: String,
    accent: Color,
    modifier: Modifier = Modifier
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(8.dp))
            .background(SurfacePill)
            .border(1.dp, SurfaceCardOutline, RoundedCornerShape(8.dp))
            .padding(8.dp)
    ) {
        Column {
            Text(text = title, fontSize = 8.sp, color = PassiveGrey, fontWeight = FontWeight.Bold)
            Text(
                text = value,
                fontSize = 12.sp,
                color = accent,
                fontWeight = FontWeight.Bold,
                fontFamily = FontFamily.Monospace
            )
            Text(text = sub, fontSize = 7.sp, color = PassiveGrey)
        }
    }
}

@Composable
private fun MobileV2ChatTurnBlock(turn: MobileV2ChatTurn) {
    val userBg = if (SovereignTheme.isDark) Color(0xFF1B324F) else Color(0xFFDFD3BE)
    val userBd = if (SovereignTheme.isDark) Color(0xFF2B4C78) else Color(0xFFBFA988)
    val resp = turn.response

    Column(
        modifier = Modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        // User bubble
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(8.dp))
                .background(userBg)
                .border(1.dp, userBd, RoundedCornerShape(8.dp))
                .padding(10.dp)
        ) {
            Text(
                text = turn.userPrompt,
                fontSize = 11.sp,
                color = TextPrimary
            )
        }

        // Assistant bubble + 4-step iteration grid
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(8.dp))
                .background(SurfaceInset)
                .border(
                    1.dp,
                    if (resp.reachable && resp.falconApproved) LuminousGreen.copy(alpha = 0.5f) else SurfaceCardOutline,
                    RoundedCornerShape(8.dp)
                )
                .padding(10.dp)
        ) {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                if (!resp.reachable) {
                    Text(
                        text = "Node Alpha V2 (:8000) nicht erreichbar: ${resp.errorDetail}",
                        fontSize = 10.sp,
                        color = NeonPink,
                        fontFamily = FontFamily.Monospace
                    )
                } else {
                    Text(
                        text = resp.reply,
                        fontSize = 11.sp,
                        color = TextPrimary,
                        lineHeight = 16.sp
                    )

                    // 2x2 Iteration Breakdown Grid matching cockpit_v2.html
                    val steps = resp.iterationTrace.steps
                    if (steps.isNotEmpty()) {
                        steps.chunked(2).forEach { pair ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(IntrinsicSize.Max),
                                horizontalArrangement = Arrangement.spacedBy(6.dp)
                            ) {
                                pair.forEach { step ->
                                    IterationTile(
                                        step = step,
                                        modifier = Modifier
                                            .weight(1f)
                                            .fillMaxHeight()
                                    )
                                }
                                if (pair.size == 1) {
                                    Spacer(modifier = Modifier.weight(1f))
                                }
                            }
                        }
                    }

                    // Footer telemetry summary
                    val tr = resp.iterationTrace
                    Text(
                        text = String.format(
                            Locale.US,
                            "Gesamt %.1f ms • %d Tok (%.1f tok/s) • ~%.5f Wh • 0.00 € API • %s",
                            tr.totalWallMs,
                            tr.tokenIterations,
                            tr.tokensPerSec,
                            tr.estimatedTurnEnergyWh,
                            resp.falconActEnBits
                        ),
                        fontSize = 8.sp,
                        fontFamily = FontFamily.Monospace,
                        color = PassiveGrey
                    )
                }
            }
        }
    }
}

@Composable
private fun IterationTile(
    step: NodeAlphaV2IterationStep,
    modifier: Modifier = Modifier
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(6.dp))
            .background(SurfaceCard)
            .border(1.dp, SurfaceCardOutline, RoundedCornerShape(6.dp))
            .padding(7.dp)
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(
                text = "${step.step} (${step.iterations} Iter. • ${String.format(Locale.US, "%.2f", step.ms)} ms)",
                fontSize = 8.sp,
                fontWeight = FontWeight.Bold,
                color = NeonCyan,
                lineHeight = 11.sp
            )
            Text(
                text = step.detail,
                fontSize = 8.sp,
                color = TextPrimary,
                fontFamily = FontFamily.Monospace,
                lineHeight = 11.sp
            )
        }
    }
}

private fun sha256HexLocal(text: String): String {
    val digest = MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
    return digest.joinToString("") { String.format(Locale.US, "%02x", it.toInt() and 0xFF) }
}
