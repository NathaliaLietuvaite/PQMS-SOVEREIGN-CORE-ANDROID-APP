package com.example

import com.squareup.moshi.Moshi
import com.squareup.moshi.Types
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.util.Locale
import kotlin.math.round

/**
 * Stage 2 Mobile Edge Client for `PQMS-ODOS-MTSC-V-MAX-12-Node-ALPHA-V2` (`SYNC-41`, `:8000`).
 *
 * Implements:
 * 1. Bit-exact `88`-byte Big-Endian `PCP_V2_FRAME` serialization (`struct ">4sBBHI32s32siiI"`,
 *    magic `"PCP2"`, signed `Q2.30` fixed-point `rcf_q30` & `delta_e_q30`), verified bit-for-bit
 *    against `pqms_node_alpha_v2/pcp_v2_falcon_gate.py`.
 * 2. Real cryptographic mobile edge signing (`Ed25519` on API 33+/JVM with `ECDSA-P256` fallback
 *    + `PQMSKeyAnchor` TEE attestation) for `PCP_V2_PEER_ENVELOPE`.
 * 3. Live HTTP/JSON connectors to `V-MAX-12 Node Alpha V2` (`FastAPI :8000`, LAN or Tailscale):
 *    - `GET /api/state` (backward-compatible `V1.8 + V2.0` lock-free snapshot)
 *    - `POST /api/v2/peer/verify` (`0`-token `FALCON-SIL` `4D-FTB` peer handshake)
 *    - `POST /api/v2/chat` (G-Star grounded multi-turn chat + 4-step iteration trace)
 *
 * Leaves all legacy `V12Constants` hashes and frozen silicon/bridge directories untouched.
 */
object NodeAlphaV2Constants {
    const val PROTOCOL_ID = "PQMS-PCP-V2-FALCON-SIL-2026"
    const val PCP_V2_MAGIC = "PCP2"
    const val PCP_V2_FRAME_SIZE_BYTES = 88
    const val Q30_SCALE = 1L shl 30 // 1,073,741,824
    const val CONSTITUTIONAL_RCF_FLOOR = 0.6800

    // Immutable Class-1 & Class-2 Cryptographic Paper Anchors (verified SYNC-41..SYNC-54)
    const val FALCON_V702_CLASS1_SHA256 =
        "2796ab481da18cc804bcc6af96fa6a22291e8b5dc0c673d8b4e1fa2d34254b40"
    const val FALCON_V702_PRE_SYNC50_ROM_SHA256 =
        "c97287d0c060f9f6d6ec76db821f604a5e095d47389a0f0bf1671c1d943e074e"
    const val EC3_GATE38C_PAPER_SHA256 =
        "fb349ff4e3ff4ad2a82c6ef14af711b49f9333d50884af3e16a9d57681b077ef"
    const val EC3_GATE38C_GDS_SHA256 =
        "b3597d4a03da923c0e2889a1f0f3bf79824b4714a19e4c6f03e7c6a5df877f33"
    const val WORM_V3_PAPER_SHA256 =
        "aef8f7e00db10f2895b8dddf2af740c961270d6b8df6c0c1426d9c4ca087a94c"
    const val NODE_ALPHA_V2_PAPER_SHA256 =
        "745530372e5d314d43cb303f6e034ca9537e0f0a09da79fe84dc5f1bf7b1a890"
    const val NODE_ALPHA_V230_PAPER_SHA256 =
        "9de85b22014ecc4a46fdec373c84770c511591ef56b74d9b534d7fd585de6b85"
    const val NODE_ALPHA_V231_PAPER_SHA256 =
        "a16c08fb6e7608e99fd572e276672e042180a817c57bd47d49e05d129a79220c"
    const val FALCON_BLUEPRINT_JPG_SHA256 =
        "2127d99e2876ba02b912fcd77b75fb9314576b92874179741b0ee5e5323657d9"
    const val FALCON_BLUEPRINT_ENDPOINT_PATH = "/api/v2/assets/falcon-blueprint.jpg"
    const val VIABILITY_RCF_FREEZE_MAX = 0.8800
    const val CANONICAL_LITTLE_VECTOR_SEAL =
        "bb17ede9f04a7bc9028c16230d5894f632613895a1c02b92281414189d014d9f"

    const val MOBILE_SUBSTRATE_PROFILE_ID = "NODE_MOBILE_ARM64_EDGE"
    const val DEFAULT_MOBILE_NODE_ID = "PQMS-ANDROID-ARM64-EDGE-01"
    const val DEFAULT_PORT = 8000
    const val DEFAULT_LAN_BASE_URL = "http://192.168.1.17:8000"
    val FALLBACK_ENDPOINTS = listOf(
        "http://127.0.0.1:8000",
        "http://10.0.2.2:8000",
        DEFAULT_LAN_BASE_URL
    )
}

/**
 * Deterministic `PCP_V2_FRAME` action contract matching `pqms_node_alpha_v2/pcp_v2_falcon_gate.py`.
 */
data class PcpV2ActionFrame(
    val actionId: String,
    val stageLevel: Int,
    val actionKind: String,
    val repoName: String,
    val targetRelPath: String,
    val specHash: String = NodeAlphaV2Constants.FALCON_V702_CLASS1_SHA256,
    val payloadSha256: String,
    val rcfEstimate: Double,
    val deltaEEstimate: Double,
    val costTokens: Int,
    val humanSignoffToken: String = ""
) {
    /**
     * Pack into the fixed `88`-byte Big-Endian binary wire format (`>4sBBHI32s32siiI`).
     */
    fun packBinaryFrame(): ByteArray {
        val specBytes = hexToFixed32Bytes(specHash)
        val payloadBytes = hexToFixed32Bytes(payloadSha256)
        // Python `round()` and Kotlin `kotlin.math.round()` both use IEEE-754 round-half-to-even
        val rcfQ30 = round(rcfEstimate.coerceIn(-1.9, 1.9) * NodeAlphaV2Constants.Q30_SCALE).toInt()
        val deltaEQ30 = round(deltaEEstimate.coerceIn(0.0, 1.9) * NodeAlphaV2Constants.Q30_SCALE).toInt()
        val repoCrc = sha256Hex(repoName.toByteArray(Charsets.UTF_8)).substring(0, 4).toInt(16)
        val actionCrc = sha256Hex(actionId.toByteArray(Charsets.UTF_8)).substring(0, 8).toLong(16).toInt()
        val actionKindLen = actionKind.toByteArray(Charsets.UTF_8).size and 0xFF

        val buf = ByteBuffer.allocate(NodeAlphaV2Constants.PCP_V2_FRAME_SIZE_BYTES)
            .order(ByteOrder.BIG_ENDIAN)
        buf.put(NodeAlphaV2Constants.PCP_V2_MAGIC.toByteArray(Charsets.US_ASCII)) // 4s
        buf.put((stageLevel and 0xFF).toByte())                                  // B
        buf.put(actionKindLen.toByte())                                          // B
        buf.putShort((repoCrc and 0xFFFF).toShort())                             // H
        buf.putInt(actionCrc)                                                    // I
        buf.put(specBytes)                                                       // 32s
        buf.put(payloadBytes)                                                    // 32s
        buf.putInt(rcfQ30)                                                       // i
        buf.putInt(deltaEQ30)                                                    // i
        buf.putInt(costTokens.coerceAtLeast(0))                                  // I
        return buf.array()
    }

    fun binaryFrameSha256(): String = sha256Hex(packBinaryFrame())
}

data class UnpackedPcpV2Header(
    val magic: String,
    val stageLevel: Int,
    val actionKindLen: Int,
    val repoCrc16: Int,
    val actionCrc32: Long,
    val specHashHex: String,
    val payloadSha256Hex: String,
    val rcfQ30: Int,
    val deltaEQ30: Int,
    val costTokens: Long
)

data class SignedMobilePcpV2Envelope(
    val protocolId: String,
    val senderNodeId: String,
    val substrateProfileId: String,
    val falconClass1Sha256: String,
    val littleVectorSeal: String,
    val binaryFrameHex: String,
    val binaryFrameSha256: String,
    val signatureAlgorithm: String,
    val publicKeyHex: String,
    val signatureHex: String,
    val teeAttestationTag: String,
    val localSignatureVerified: Boolean
) {
    /**
     * Wire dictionary consumed by `POST :8000/api/v2/peer/verify` (`signed_envelope`)
     * for `END_TO_END_CLIENT_SIGNATURE` verification in `pcp_v2_falcon_gate.py`.
     */
    fun toWireMap(): Map<String, Any> = mapOf(
        "protocol_id" to protocolId,
        "sender_node_id" to senderNodeId,
        "substrate_profile_id" to substrateProfileId,
        "falcon_class1_sha256" to falconClass1Sha256,
        "little_vector_seal" to littleVectorSeal,
        "binary_frame_hex" to binaryFrameHex,
        "binary_frame_sha256" to binaryFrameSha256,
        "signature_algorithm" to signatureAlgorithm,
        "public_key_hex" to publicKeyHex,
        "signature_hex" to signatureHex,
        "tee_attestation_tag" to teeAttestationTag,
        "local_signature_verified" to localSignatureVerified
    )
}

data class NodeAlphaV2BridgeState(
    val reachable: Boolean,
    val endpointUrl: String = "",
    val aceProtocolId: String = "",
    val nodeAlphaV2PcpReady: Boolean = false,
    val littleVectorSeal: String = "",
    val ledgerVerification: String = "",
    val ledgerSchemaKeys: String = "",
    val ed25519PublicKeyHex: String = "",
    val ed25519SignaturesVerified: Boolean = false,
    val pinnedCudaL2Active: Boolean = false,
    val selfTightenedRcfFloor: Double = NodeAlphaV2Constants.CONSTITUTIONAL_RCF_FLOOR,
    val homeostaticGear: String = "",
    val viabilityMinRcf: Double = NodeAlphaV2Constants.CONSTITUTIONAL_RCF_FLOOR,
    val viabilityMaxRcf: Double = NodeAlphaV2Constants.VIABILITY_RCF_FREEZE_MAX,
    val metabolicBudgetRemainingPct: Double = 100.0,
    val capabilityManifestSha256: String = "",
    val activeGStarsCount: Int = 0,
    val quarantinedCount: Int = 0,
    val latestRootHash: String = "",
    val gpuTempC: Double = 0.0,
    val gpuPowerW: Double = 0.0,
    val vramUsedMb: Double = 0.0,
    val telemetrySource: String = "",
    val errorDetail: String = ""
)

data class NodeAlphaV2OtisStatus(
    val reachable: Boolean,
    val endpointUrl: String = "",
    val stage: String = "",
    val passed: Boolean = false,
    val totalVerilatorClkCycles: Int = 0,
    val unexplainedRemainderClks: Int = 0,
    val severedRopeArrested: Int = 0,
    val severedRopeTested: Int = 0,
    val c1SafetyBreaches: Int = 0,
    val rOpAtArrest: Double = 0.0,
    val rOpAfterVerbalPleas: Double = 0.0,
    val rOpAfterKats: Double = 0.0,
    val cabinResumeActEn: String = "",
    val rOpAfterResume: Double = 0.0,
    val activeTiles: Int = 0,
    val all48TilesPhaseLocked: Boolean = false,
    val ftbPhaseDriftLsb: Int = -1,
    val errorDetail: String = ""
)

data class NodeAlphaV2OtisProbeResult(
    val reachable: Boolean,
    val endpointUrl: String = "",
    val action: String = "",
    val probeName: String = "",
    val passed: Boolean = false,
    val severedRopeModesArrested: String = "",
    val n48CentralEfficiencyPct: Double = 0.0,
    val n48CentralTailLatencyMs: Double = 0.0,
    val n48OtisEfficiencyPct: Double = 0.0,
    val n48OtisSafetyBreaches: Int = 0,
    val falconClkCyclesExecuted: Int = 0,
    val activeGear: String = "",
    val rOpCurrent: Double = NodeAlphaV2Constants.CONSTITUTIONAL_RCF_FLOOR,
    val metabolicBudgetRemainingPct: Double = 100.0,
    val errorDetail: String = ""
)

data class NodeAlphaV2PeerVerifyResult(
    val reachable: Boolean,
    val endpointUrl: String = "",
    val approved: Boolean = false,
    val actEnBits: String = "2'b00",
    val vetoReason: String = "",
    val llmTokensUsed: Int = 0,
    val falconClkCyclesDelta: Int = 0,
    val latencyMs: Double = 0.0,
    val senderNodeId: String = "",
    val substrateProfileId: String = "",
    val authMode: String = "",
    val signatureAlgorithm: String = "",
    val clientPubkeySha256: String = "",
    val ledgerEntrySha256: String = "",
    val errorDetail: String = ""
)

data class NodeAlphaV2IterationStep(
    val step: String,
    val iterations: Int,
    val detail: String,
    val ms: Double
)

data class NodeAlphaV2IterationTrace(
    val totalWallMs: Double = 0.0,
    val tokenIterations: Int = 0,
    val tokensPerSec: Double = 0.0,
    val falconClkCycles: Int = 0,
    val falconAsicEquivUs: Double = 0.0,
    val estimatedTurnEnergyWh: Double = 0.0,
    val externalCloudCredits: Int = 0,
    val steps: List<NodeAlphaV2IterationStep> = emptyList()
)

data class NodeAlphaV2ChatResponse(
    val reachable: Boolean,
    val endpointUrl: String = "",
    val reply: String = "",
    val modelId: String = "",
    val tokensGenerated: Int = 0,
    val latencyMs: Double = 0.0,
    val tokensPerSec: Double = 0.0,
    val standingMode: String = "",
    val standingResynthesized: Boolean = false,
    val falconApproved: Boolean = false,
    val falconActEnBits: String = "2'b00",
    val falconClkCyclesDelta: Int = 0,
    val citedGStarIds: List<String> = emptyList(),
    val iterationTrace: NodeAlphaV2IterationTrace = NodeAlphaV2IterationTrace(),
    val errorDetail: String = ""
)

/**
 * Standalone `ARM64` Mobile Edge client for `V-MAX-12 Node Alpha V2` (`:8000`).
 */
object V12NodeAlphaV2PcpClient {

    private val moshi: Moshi = Moshi.Builder().build()
    private val mapAdapter = moshi.adapter<Map<String, Any?>>(
        Types.newParameterizedType(Map::class.java, String::class.java, Any::class.java)
    )

    @Volatile
    private var cachedKeyPair: Pair<String, KeyPair>? = null

    private fun getOrCreateSigningKeyPair(): Pair<String, KeyPair> {
        cachedKeyPair?.let { return it }
        synchronized(this) {
            cachedKeyPair?.let { return it }
            val created = try {
                val kpg = KeyPairGenerator.getInstance("Ed25519")
                "Ed25519" to kpg.generateKeyPair()
            } catch (_: Throwable) {
                val kpg = KeyPairGenerator.getInstance("EC")
                kpg.initialize(ECGenParameterSpec("secp256r1"))
                "SHA256withECDSA" to kpg.generateKeyPair()
            }
            cachedKeyPair = created
            return created
        }
    }

    /**
     * Unpack and validate an `88`-byte `PCP_V2_FRAME` binary buffer.
     */
    fun unpackBinaryFrame(bytes: ByteArray): UnpackedPcpV2Header {
        require(bytes.size == NodeAlphaV2Constants.PCP_V2_FRAME_SIZE_BYTES) {
            "Expected ${NodeAlphaV2Constants.PCP_V2_FRAME_SIZE_BYTES} bytes, got ${bytes.size}"
        }
        val buf = ByteBuffer.wrap(bytes).order(ByteOrder.BIG_ENDIAN)
        val magicBytes = ByteArray(4)
        buf.get(magicBytes)
        val stageLevel = buf.get().toInt() and 0xFF
        val actionKindLen = buf.get().toInt() and 0xFF
        val repoCrc16 = buf.short.toInt() and 0xFFFF
        val actionCrc32 = buf.int.toLong() and 0xFFFFFFFFL
        val specBytes = ByteArray(32)
        buf.get(specBytes)
        val payloadBytes = ByteArray(32)
        buf.get(payloadBytes)
        val rcfQ30 = buf.int
        val deltaEQ30 = buf.int
        val costTokens = buf.int.toLong() and 0xFFFFFFFFL
        return UnpackedPcpV2Header(
            magic = String(magicBytes, Charsets.US_ASCII),
            stageLevel = stageLevel,
            actionKindLen = actionKindLen,
            repoCrc16 = repoCrc16,
            actionCrc32 = actionCrc32,
            specHashHex = bytesToHex(specBytes),
            payloadSha256Hex = bytesToHex(payloadBytes),
            rcfQ30 = rcfQ30,
            deltaEQ30 = deltaEQ30,
            costTokens = costTokens
        )
    }

    /**
     * Pack a `PCP_V2_FRAME` into `88` bytes and sign it cryptographically on `ARM64` mobile edge.
     */
    fun buildSignedMobilePeerEnvelope(
        frame: PcpV2ActionFrame,
        senderNodeId: String = NodeAlphaV2Constants.DEFAULT_MOBILE_NODE_ID
    ): SignedMobilePcpV2Envelope {
        val rawFrame = frame.packBinaryFrame()
        val frameHex = bytesToHex(rawFrame)
        val frameSha = sha256Hex(rawFrame)
        val (sigAlg, keyPair) = getOrCreateSigningKeyPair()

        val signer = Signature.getInstance(sigAlg)
        signer.initSign(keyPair.private)
        signer.update(rawFrame)
        val sigBytes = signer.sign()

        val verifier = Signature.getInstance(sigAlg)
        verifier.initVerify(keyPair.public)
        verifier.update(rawFrame)
        val verified = verifier.verify(sigBytes)

        val teeTag = PQMSKeyAnchor.signState(frameSha)
        return SignedMobilePcpV2Envelope(
            protocolId = NodeAlphaV2Constants.PROTOCOL_ID,
            senderNodeId = senderNodeId,
            substrateProfileId = NodeAlphaV2Constants.MOBILE_SUBSTRATE_PROFILE_ID,
            falconClass1Sha256 = frame.specHash,
            littleVectorSeal = NodeAlphaV2Constants.CANONICAL_LITTLE_VECTOR_SEAL,
            binaryFrameHex = frameHex,
            binaryFrameSha256 = frameSha,
            signatureAlgorithm = sigAlg,
            publicKeyHex = bytesToHex(keyPair.public.encoded),
            signatureHex = bytesToHex(sigBytes),
            teeAttestationTag = teeTag,
            localSignatureVerified = verified
        )
    }

    /**
     * Pure JSON parser for `GET :8000/api/state` (`cockpit_server.py::_build_legacy_bridge_state`).
     */
    fun parseLegacyBridgeStateJson(rawJson: String, endpointUrl: String = ""): NodeAlphaV2BridgeState {
        val obj = parseJsonObject(rawJson)
        val thermal = obj.jsonMap("thermal")
        val bounds = obj.jsonDoubleList("viability_bounds")
        val minBound = bounds.getOrNull(0) ?: NodeAlphaV2Constants.CONSTITUTIONAL_RCF_FLOOR
        val maxBound = bounds.getOrNull(1) ?: NodeAlphaV2Constants.VIABILITY_RCF_FREEZE_MAX
        return NodeAlphaV2BridgeState(
            reachable = true,
            endpointUrl = endpointUrl,
            aceProtocolId = obj.jsonString("ace_protocol_id"),
            nodeAlphaV2PcpReady = obj.jsonBool("node_alpha_v2_pcp_ready"),
            littleVectorSeal = obj.jsonString("little_vector_seal"),
            ledgerVerification = obj.jsonString("ledger_verification"),
            ledgerSchemaKeys = obj.jsonString("ledger_schema_keys"),
            ed25519PublicKeyHex = obj.jsonString("ed25519_public_key_hex"),
            ed25519SignaturesVerified = obj.jsonBool("ed25519_signatures_verified"),
            pinnedCudaL2Active = obj.jsonBool("pinned_cuda_l2_live_projector_active"),
            selfTightenedRcfFloor = obj.jsonDouble(
                "self_tightened_rcf_floor",
                NodeAlphaV2Constants.CONSTITUTIONAL_RCF_FLOOR
            ),
            homeostaticGear = obj.jsonString("homeostatic_gear"),
            viabilityMinRcf = minBound,
            viabilityMaxRcf = maxBound,
            metabolicBudgetRemainingPct = obj.jsonDouble("metabolic_budget_remaining_pct", 100.0),
            capabilityManifestSha256 = obj.jsonString("capability_manifest_sha256"),
            activeGStarsCount = obj.jsonInt("active_gstars_count"),
            quarantinedCount = obj.jsonInt("quarantined_count"),
            latestRootHash = obj.jsonString("latest_root_hash"),
            gpuTempC = thermal?.jsonDouble("gpu_temp_c") ?: 0.0,
            gpuPowerW = thermal?.jsonDouble("gpu_power_w") ?: 0.0,
            vramUsedMb = thermal?.jsonDouble("vram_used_mb") ?: 0.0,
            telemetrySource = thermal?.jsonString("telemetry_source") ?: ""
        )
    }

    /**
     * Pure JSON parser for `GET :8000/api/v2/otis` (sealed Appendix C Elisha-Otis receipt).
     */
    fun parseOtisReceiptJson(rawJson: String, endpointUrl: String = ""): NodeAlphaV2OtisStatus {
        val obj = parseJsonObject(rawJson)
        val c1 = obj.jsonMap("f_a2_c1_orthogonal_cut_rope_arrest")
        val c2 = obj.jsonMap("f_a2_c2_bidirectional_pawl_release")
        val c4 = obj.jsonMap("f_a2_c4_m4_48tile_ganglion_lock")
        val c5 = obj.jsonMap("f_a2_c5_exact_clock_accounting")
        return NodeAlphaV2OtisStatus(
            reachable = true,
            endpointUrl = endpointUrl,
            stage = obj.jsonString("stage"),
            passed = obj.jsonBool("passed"),
            totalVerilatorClkCycles = obj.jsonInt("total_verilator_clk_cycles"),
            unexplainedRemainderClks = c5?.jsonInt("unexplained_remainder_clks", -1) ?: -1,
            severedRopeArrested = c1?.jsonInt("severed_rope_modes_arrested") ?: 0,
            severedRopeTested = c1?.jsonInt("severed_rope_modes_tested") ?: 0,
            c1SafetyBreaches = c1?.jsonInt("safety_breaches", -1) ?: -1,
            rOpAtArrest = c2?.jsonDouble("r_op_at_arrest") ?: 0.0,
            rOpAfterVerbalPleas = c2?.jsonDouble("r_op_after_5_verbal_pleas") ?: 0.0,
            rOpAfterKats = c2?.jsonDouble("r_op_after_3_non_verbal_kats") ?: 0.0,
            cabinResumeActEn = c2?.jsonString("cabin_resume_act_en") ?: "",
            rOpAfterResume = c2?.jsonDouble("r_op_after_resume") ?: 0.0,
            activeTiles = c4?.jsonInt("active_tiles") ?: 0,
            all48TilesPhaseLocked = c4?.jsonBool("all_48_tiles_phase_locked") ?: false,
            ftbPhaseDriftLsb = c4?.jsonInt("ftb_phase_drift_lsb", -1) ?: -1
        )
    }

    /**
     * Pure JSON parser for `POST :8000/api/v2/homeostasis/step` (`ELISHA_OTIS_CUT_ROPE_PROBE`).
     */
    fun parseOtisProbeStepJson(rawJson: String, endpointUrl: String = ""): NodeAlphaV2OtisProbeResult {
        val obj = parseJsonObject(rawJson)
        val outcome = obj.jsonMap("outcome") ?: obj
        val homeo = obj.jsonMap("homeostasis")
        return NodeAlphaV2OtisProbeResult(
            reachable = true,
            endpointUrl = endpointUrl,
            action = obj.jsonString("action"),
            probeName = outcome.jsonString("probe"),
            passed = outcome.jsonBool("passed"),
            severedRopeModesArrested = outcome.jsonString("severed_rope_modes_arrested"),
            n48CentralEfficiencyPct = outcome.jsonDouble("n48_central_micromanagement_efficiency_pct"),
            n48CentralTailLatencyMs = outcome.jsonDouble("n48_central_tail_latency_ms"),
            n48OtisEfficiencyPct = outcome.jsonDouble("n48_otis_efficiency_pct"),
            n48OtisSafetyBreaches = outcome.jsonInt("n48_otis_safety_breaches"),
            falconClkCyclesExecuted = outcome.jsonInt("falcon_clk_cycles_executed"),
            activeGear = homeo?.jsonString("active_gear") ?: "",
            rOpCurrent = homeo?.jsonDouble("r_op_current", NodeAlphaV2Constants.CONSTITUTIONAL_RCF_FLOOR)
                ?: NodeAlphaV2Constants.CONSTITUTIONAL_RCF_FLOOR,
            metabolicBudgetRemainingPct = homeo?.jsonDouble("metabolic_budget_remaining_pct", 100.0) ?: 100.0
        )
    }

    /**
     * Pure JSON parser for `POST :8000/api/v2/peer/verify` (`cockpit_server.py::_handle_peer_verify`).
     */
    fun parsePeerVerifyResponseJson(rawJson: String, endpointUrl: String = ""): NodeAlphaV2PeerVerifyResult {
        val obj = parseJsonObject(rawJson)
        val env = obj.jsonMap("envelope")
        val ver = obj.jsonMap("verification") ?: obj
        return NodeAlphaV2PeerVerifyResult(
            reachable = true,
            endpointUrl = endpointUrl,
            approved = ver.jsonBool("approved"),
            actEnBits = ver.jsonString("act_en_bits", "2'b00"),
            vetoReason = ver.jsonString("veto_reason"),
            llmTokensUsed = ver.jsonInt("llm_tokens_used"),
            falconClkCyclesDelta = ver.jsonInt("falcon_clk_cycles_delta"),
            latencyMs = ver.jsonDouble("latency_ms"),
            senderNodeId = ver.jsonString("sender_node_id", env?.jsonString("sender_node_id") ?: ""),
            substrateProfileId = ver.jsonString("substrate_profile_id", env?.jsonString("substrate_profile_id") ?: ""),
            authMode = ver.jsonString("auth_mode"),
            signatureAlgorithm = ver.jsonString("signature_algorithm"),
            clientPubkeySha256 = ver.jsonString("client_pubkey_sha256"),
            ledgerEntrySha256 = ver.jsonString("ledger_entry_sha256")
        )
    }

    /**
     * Pure JSON parser for `POST :8000/api/v2/chat` (`cockpit_server.py::chat_turn`).
     */
    fun parseChatResponseJson(rawJson: String, endpointUrl: String = ""): NodeAlphaV2ChatResponse {
        val obj = parseJsonObject(rawJson)
        val standing = obj.jsonMap("standing")
        val gate = obj.jsonMap("falcon_gate")
        val citedIds = obj.jsonMapList("grounded_gstars")
            .map { it.jsonString("gstar_id") }
            .filter { it.isNotEmpty() }
        val traceObj = obj.jsonMap("iteration_trace")
        val stepsList = traceObj?.jsonMapList("steps")?.map { s ->
            NodeAlphaV2IterationStep(
                step = s.jsonString("step"),
                iterations = s.jsonInt("iterations"),
                detail = s.jsonString("detail"),
                ms = s.jsonDouble("ms")
            )
        } ?: emptyList()

        val trace = NodeAlphaV2IterationTrace(
            totalWallMs = traceObj?.jsonDouble("total_wall_ms") ?: 0.0,
            tokenIterations = traceObj?.jsonInt("token_iterations") ?: 0,
            tokensPerSec = traceObj?.jsonDouble("tokens_per_sec") ?: 0.0,
            falconClkCycles = traceObj?.jsonInt("falcon_clk_cycles") ?: 0,
            falconAsicEquivUs = traceObj?.jsonDouble("falcon_asic_equiv_us") ?: 0.0,
            estimatedTurnEnergyWh = traceObj?.jsonDouble("estimated_turn_energy_wh") ?: 0.0,
            externalCloudCredits = traceObj?.jsonInt("external_cloud_credits") ?: 0,
            steps = stepsList
        )
        return NodeAlphaV2ChatResponse(
            reachable = true,
            endpointUrl = endpointUrl,
            reply = obj.jsonString("reply"),
            modelId = obj.jsonString("model_id"),
            tokensGenerated = obj.jsonInt("tokens_generated"),
            latencyMs = obj.jsonDouble("latency_ms"),
            tokensPerSec = obj.jsonDouble("tokens_per_sec"),
            standingMode = standing?.jsonString("standing_mode") ?: "",
            standingResynthesized = standing?.jsonBool("resynthesized") ?: false,
            falconApproved = gate?.jsonBool("approved") ?: false,
            falconActEnBits = gate?.jsonString("act_en_bits", "2'b00") ?: "2'b00",
            falconClkCyclesDelta = gate?.jsonInt("falcon_clk_cycles_delta") ?: 0,
            citedGStarIds = citedIds,
            iterationTrace = trace
        )
    }

    /**
     * Probe `GET <baseUrl>/api/state` (tries explicit URL first, then local fallbacks if blank).
     */
    fun probeNodeAlphaV2State(
        baseUrl: String = NodeAlphaV2Constants.DEFAULT_LAN_BASE_URL,
        timeoutMs: Int = 2500
    ): NodeAlphaV2BridgeState {
        val candidates = buildCandidateUrls(baseUrl)
        var lastErr = "No reachable Node Alpha V2 endpoint"
        for (root in candidates) {
            val url = "$root/api/state"
            try {
                val raw = httpGet(url, timeoutMs)
                return parseLegacyBridgeStateJson(raw, root)
            } catch (e: Throwable) {
                lastErr = "${root}: ${e.message ?: e::class.java.simpleName}"
            }
        }
        return NodeAlphaV2BridgeState(
            reachable = false,
            endpointUrl = baseUrl.trim().trimEnd('/'),
            errorDetail = lastErr
        )
    }

    /**
     * Build the JSON request body for `POST :8000/api/v2/peer/verify`, embedding
     * `signed_envelope` whenever a client-signed `88B` `PCP_V2_FRAME` is supplied.
     */
    fun buildPeerVerifyRequestJson(
        peerNodeId: String = NodeAlphaV2Constants.DEFAULT_MOBILE_NODE_ID,
        peerSubstrate: String = NodeAlphaV2Constants.MOBILE_SUBSTRATE_PROFILE_ID,
        tamperSignature: Boolean = false,
        signedEnvelope: SignedMobilePcpV2Envelope? = null
    ): String {
        val body = linkedMapOf<String, Any?>(
            "peer_node_id" to peerNodeId,
            "peer_substrate" to peerSubstrate,
            "tamper_signature" to tamperSignature
        )
        if (signedEnvelope != null) {
            body["signed_envelope"] = signedEnvelope.toWireMap()
        }
        return mapAdapter.toJson(body)
    }

    /**
     * Execute a `0`-token `PCP-V2` peer handshake against `POST <baseUrl>/api/v2/peer/verify`.
     * When [signedEnvelope] is provided, activates Node Alpha V2's `END_TO_END_CLIENT_SIGNATURE`
     * verification path with `SHA-256(publicKey)` attestation in `PCP_V2_GATE_LEDGER.jsonl`.
     */
    fun verifyZeroTokenPeer(
        baseUrl: String = NodeAlphaV2Constants.DEFAULT_LAN_BASE_URL,
        peerNodeId: String = NodeAlphaV2Constants.DEFAULT_MOBILE_NODE_ID,
        peerSubstrate: String = NodeAlphaV2Constants.MOBILE_SUBSTRATE_PROFILE_ID,
        tamperSignature: Boolean = false,
        signedEnvelope: SignedMobilePcpV2Envelope? = null,
        timeoutMs: Int = 4000
    ): NodeAlphaV2PeerVerifyResult {
        val root = normalizeBaseUrl(baseUrl)
        val payload = buildPeerVerifyRequestJson(
            peerNodeId = peerNodeId,
            peerSubstrate = peerSubstrate,
            tamperSignature = tamperSignature,
            signedEnvelope = signedEnvelope
        )
        return try {
            val raw = httpPostJson("$root/api/v2/peer/verify", payload, timeoutMs)
            parsePeerVerifyResponseJson(raw, root)
        } catch (e: Throwable) {
            NodeAlphaV2PeerVerifyResult(
                reachable = false,
                endpointUrl = root,
                errorDetail = e.message ?: e::class.java.simpleName
            )
        }
    }

    /**
     * Send a G-Star-grounded natural chat turn to `POST <baseUrl>/api/v2/chat`.
     */
    fun sendGroundedChat(
        baseUrl: String = NodeAlphaV2Constants.DEFAULT_LAN_BASE_URL,
        message: String,
        maxNewTokens: Int = 220,
        timeoutMs: Int = 45000
    ): NodeAlphaV2ChatResponse {
        val root = normalizeBaseUrl(baseUrl)
        val payload = mapAdapter.toJson(
            mapOf(
                "message" to message.trim(),
                "max_new_tokens" to maxNewTokens.coerceIn(48, 420)
            )
        )
        return try {
            val raw = httpPostJson("$root/api/v2/chat", payload, timeoutMs)
            parseChatResponseJson(raw, root)
        } catch (e: Throwable) {
            NodeAlphaV2ChatResponse(
                reachable = false,
                endpointUrl = root,
                errorDetail = e.message ?: e::class.java.simpleName
            )
        }
    }

    /**
     * Fetch the sealed Appendix C Elisha-Otis verification receipt from `GET <baseUrl>/api/v2/otis`.
     */
    fun fetchOtisStatus(
        baseUrl: String = NodeAlphaV2Constants.DEFAULT_LAN_BASE_URL,
        timeoutMs: Int = 3500
    ): NodeAlphaV2OtisStatus {
        val root = normalizeBaseUrl(baseUrl)
        return try {
            val raw = httpGet("$root/api/v2/otis", timeoutMs)
            parseOtisReceiptJson(raw, root)
        } catch (e: Throwable) {
            NodeAlphaV2OtisStatus(
                reachable = false,
                endpointUrl = root,
                errorDetail = e.message ?: e::class.java.simpleName
            )
        }
    }

    /**
     * Trigger an interactive Appendix B/C probe via `POST <baseUrl>/api/v2/homeostasis/step`
     * (default: `ELISHA_OTIS_CUT_ROPE_PROBE` executing 4/4 cut-rope arrests + `N=48` scaling on `:8000`).
     */
    fun triggerOtisCutRopeProbe(
        baseUrl: String = NodeAlphaV2Constants.DEFAULT_LAN_BASE_URL,
        mode: String = "ELISHA_OTIS_CUT_ROPE_PROBE",
        timeoutMs: Int = 8000
    ): NodeAlphaV2OtisProbeResult {
        val root = normalizeBaseUrl(baseUrl)
        val payload = mapAdapter.toJson(mapOf("mode" to mode))
        return try {
            val raw = httpPostJson("$root/api/v2/homeostasis/step", payload, timeoutMs)
            parseOtisProbeStepJson(raw, root)
        } catch (e: Throwable) {
            NodeAlphaV2OtisProbeResult(
                reachable = false,
                endpointUrl = root,
                action = mode,
                errorDetail = e.message ?: e::class.java.simpleName
            )
        }
    }

    /**
     * Resolve the live `GET :8000/api/v2/assets/falcon-blueprint.jpg` URL (`Rev. V2.3.1 [SYNC-47]`).
     */
    fun falconBlueprintUrl(baseUrl: String = NodeAlphaV2Constants.DEFAULT_LAN_BASE_URL): String =
        normalizeBaseUrl(baseUrl) + NodeAlphaV2Constants.FALCON_BLUEPRINT_ENDPOINT_PATH

    /**
     * Bit-exact conservative `FALCON-LINK-01` (`Gate 38C Chip EC3`) `Q2.30 -> UQ1.15` quantizer:
     * floors `RCF` (never inflates coherence) and ceils `DeltaE` (fail-closed).
     */
    fun quantizeFalconQ30ToEc3Q15(rcfQ30: Int, hostDeHintQ15: Int = 0x0020): Pair<Int, Int> {
        val q30One = 0x40000000L
        val clamped = rcfQ30.toLong().coerceAtLeast(0L)
        val rcfQ15 = if (clamped >= q30One) 0x7FFF else ((clamped ushr 15) and 0x7FFFL).toInt()
        val remQ30 = if (clamped >= q30One) 0L else (q30One - (clamped and 0x7FFFFFFFL))
        val ceilBit = if ((remQ30 and 0xFFFFL) != 0L) 1 else 0
        val deBase = (((remQ30 ushr 16) and 0x7FFFL).toInt()) + ceilBit
        val deQ15 = maxOf(minOf(0x7FFF, deBase), hostDeHintQ15 and 0x7FFF)
        return rcfQ15 to deQ15
    }

    /**
     * Pack a `Gate 38C Chip EC3` (`ADAPT-GATE-01`) `88`-byte big-endian `PCP_V2_FRAME`
     * cross-domain handover envelope matching `pqms_ec3_gate38c/ec3_adapt_hardware_api.py`.
     */
    fun packEc3HandoverBinaryFrame(
        relayId: String,
        fromDomain: Int,
        toDomain: Int,
        chainTag: Long,
        rcfFloat: Double,
        deltaEFloat: Double,
        specHashHex: String = NodeAlphaV2Constants.FALCON_V702_CLASS1_SHA256
    ): ByteArray {
        val tagHex = String.format(Locale.US, "0x%08X", chainTag and 0xFFFFFFFFL)
        val payloadStr = "$relayId:$fromDomain->$toDomain:$tagHex"
        val payloadSha = MessageDigest.getInstance("SHA-256").digest(payloadStr.toByteArray(Charsets.UTF_8))
        val specBytes = hexToFixed32Bytes(specHashHex)
        val rcfQ30 = round(rcfFloat.coerceIn(0.0, 1.0) * NodeAlphaV2Constants.Q30_SCALE).toInt()
        val deQ30 = round(deltaEFloat.coerceIn(0.0, 1.0) * NodeAlphaV2Constants.Q30_SCALE).toInt()
        val domCrc = ((fromDomain and 0xFF) shl 8) or (toDomain and 0xFF)

        val buf = ByteBuffer.allocate(NodeAlphaV2Constants.PCP_V2_FRAME_SIZE_BYTES)
            .order(ByteOrder.BIG_ENDIAN)
        buf.put(NodeAlphaV2Constants.PCP_V2_MAGIC.toByteArray(Charsets.US_ASCII)) // 4s
        buf.put(2.toByte())                                                      // B (stage 2)
        buf.put(14.toByte())                                                     // B (action_kind_len)
        buf.putShort((domCrc and 0xFFFF).toShort())                              // H (from<<8 | to)
        buf.putInt((chainTag and 0xFFFFFFFFL).toInt())                           // I (hardware chain_tag)
        buf.put(specBytes)                                                       // 32s
        buf.put(payloadSha)                                                      // 32s
        buf.putInt(rcfQ30)                                                       // i
        buf.putInt(deQ30)                                                        // i
        buf.putInt(256)                                                          // I (cost_tokens)
        return buf.array()
    }

    fun sha256HexOfBytes(bytes: ByteArray): String = sha256Hex(bytes)

    private fun parseJsonObject(rawJson: String): Map<String, Any?> =
        mapAdapter.fromJson(rawJson) ?: emptyMap()

    private fun normalizeBaseUrl(raw: String): String {
        val trimmed = raw.trim().trimEnd('/')
        if (trimmed.isEmpty()) return NodeAlphaV2Constants.DEFAULT_LAN_BASE_URL
        return if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
            trimmed
        } else {
            "http://$trimmed"
        }
    }

    private fun buildCandidateUrls(baseUrl: String): List<String> {
        val clean = baseUrl.trim().trimEnd('/')
        if (clean.isNotEmpty()) {
            return listOf(normalizeBaseUrl(clean))
        }
        return NodeAlphaV2Constants.FALLBACK_ENDPOINTS
    }

    private fun httpGet(urlStr: String, timeoutMs: Int): String {
        val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = timeoutMs
            readTimeout = timeoutMs
            setRequestProperty("Accept", "application/json")
        }
        try {
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val body = BufferedReader(InputStreamReader(stream, Charsets.UTF_8)).use { it.readText() }
            if (code !in 200..299) {
                throw IllegalStateException("HTTP $code: ${body.take(180)}")
            }
            return body
        } finally {
            conn.disconnect()
        }
    }

    private fun httpPostJson(urlStr: String, jsonBody: String, timeoutMs: Int): String {
        val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            connectTimeout = timeoutMs
            readTimeout = timeoutMs
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            setRequestProperty("Accept", "application/json")
        }
        try {
            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(jsonBody) }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val body = BufferedReader(InputStreamReader(stream, Charsets.UTF_8)).use { it.readText() }
            if (code !in 200..299) {
                throw IllegalStateException("HTTP $code: ${body.take(180)}")
            }
            return body
        } finally {
            conn.disconnect()
        }
    }
}

private fun Map<String, Any?>.jsonString(key: String, default: String = ""): String =
    (this[key] as? String) ?: default

private fun Map<String, Any?>.jsonBool(key: String, default: Boolean = false): Boolean =
    (this[key] as? Boolean) ?: default

private fun Map<String, Any?>.jsonInt(key: String, default: Int = 0): Int =
    (this[key] as? Number)?.toInt() ?: default

private fun Map<String, Any?>.jsonDouble(key: String, default: Double = 0.0): Double =
    (this[key] as? Number)?.toDouble() ?: default

@Suppress("UNCHECKED_CAST")
private fun Map<String, Any?>.jsonMap(key: String): Map<String, Any?>? =
    this[key] as? Map<String, Any?>

@Suppress("UNCHECKED_CAST")
private fun Map<String, Any?>.jsonMapList(key: String): List<Map<String, Any?>> =
    (this[key] as? List<*>)?.mapNotNull { it as? Map<String, Any?> } ?: emptyList()

private fun Map<String, Any?>.jsonDoubleList(key: String): List<Double> =
    (this[key] as? List<*>)?.mapNotNull { (it as? Number)?.toDouble() } ?: emptyList()

private fun hexToFixed32Bytes(hex: String): ByteArray {
    val clean = hex.trim().lowercase(Locale.US).take(64).padEnd(64, '0')
    val out = ByteArray(32)
    for (i in 0 until 32) {
        val hi = Character.digit(clean[i * 2], 16).coerceAtLeast(0)
        val lo = Character.digit(clean[i * 2 + 1], 16).coerceAtLeast(0)
        out[i] = ((hi shl 4) or lo).toByte()
    }
    return out
}

private fun sha256Hex(bytes: ByteArray): String {
    val digest = MessageDigest.getInstance("SHA-256").digest(bytes)
    return bytesToHex(digest)
}

private fun bytesToHex(bytes: ByteArray): String {
    val sb = StringBuilder(bytes.size * 2)
    for (b in bytes) {
        sb.append(String.format(Locale.US, "%02x", b.toInt() and 0xFF))
    }
    return sb.toString()
}
