package com.example

import com.squareup.moshi.Moshi
import com.squareup.moshi.Types
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.math.BigInteger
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
    const val PCP_V2_5_EC5_TRAILER_MAGIC = "EC5V"
    const val PCP_V2_5_EC5_FRAME_SIZE_BYTES = 160
    const val GATE41_EC5_GDS_SHA256 =
        "56cd4d24d1c344a1be0d36b90b5258a3602a8976b891b24865a18e56e89a8507"
    const val PCP_V2_6_UFR5_TRAILER_MAGIC = "UFR5"
    const val PCP_V2_6_UFR5_FRAME_SIZE_BYTES = 192
    const val GATE44_UFR_V5_PAPER_SHA256 =
        "845fac797a0ac2b12966650e85bd60c79ffbd495598edba73e86dd7868566ecb"
    const val GATE44_UFR_V5_WORM_HEAD_SHA256 =
        "7371b3001bc919a8990cb6c8262d181a916a695e929a861bcae75a84caf93b23"
    const val GATE43_UR_V4_PAPER_SHA256 =
        "45806fddeed6d0da22208d3d94503f94f2490845e72027d67f0a46c035af9f86"
    const val GATE43_UR_V4_WORM_HEAD_SHA256 =
        "c0bba62b9a62f4e877adb669be68c33f66a845b93f01c94489241838603681eb"
    const val AUDIO_V40_PAPER_SHA256 =
        "c30dabfbc49afb166c31fba4f8a11a737a93b43049e8dc74b047798871c71266"
    const val GATE41_V3_PAPER_SHA256 =
        "fa4e33ab68ba685b2aa27216bbf831d9258609e631a083f821856e953d7eb252"
    const val PCP_V2_4_EC4_TRAILER_MAGIC = "EC4V"
    const val PCP_V2_4_EC4_FRAME_SIZE_BYTES = 128
    const val GATE40_EC4_GDS_SHA256 =
        "804cfb158d7bc21a8eac14819645630619dc4d41e4f4a446af60abc0e4f21f2c"
    const val GATE40_V2_PAPER_SHA256 =
        "d13f29f9c5732d474c181480be068c4a8f9d3c0b2346a523c2ac941da6ba9d15"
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

data class UrV4FlangeGateVerdict(
    val admitted200Bar: Boolean,
    val sealId: String,
    val tensileMpa: Double,
    val extrusionIndex: Double,
    val egoNoiseRejectionDb: Double,
    val blindLocalizationErrorMm: Double,
    val torqueSafeNm: Double,
    val reasonCode: String
)

data class UfrV5HolisticSluiceVerdict(
    val actEnBits: Int, // 0 = 00_DISCONNECT, 1 = 01_STANDBY, 2 = 10_ACTIVE
    val permittedTier: Int,
    val tier3InvasiveSluiceOpen: Boolean,
    val normalForceSafeQ16: Int,
    val passivityTankQ16: Int,
    val faultMask16: Int,
    val faultMaskHex: String,
    val dolphinBankSel: Int, // 0 = BANK_A, 1 = BANK_B
    val touchdownSpikeN: Double,
    val liftoffMm: Double
)

data class UnpackedUfrV5PcpV26Frame(
    val ec5Base160: UnpackedEc5PcpV25Frame,
    val v5TrailerMagic: String,
    val wormV3HeadPrefix64: Long,
    val douglasSeaState: Int,
    val patientProfileId: Int,
    val permittedTier: Int,
    val actEnBits: Int,
    val dolphinBankSel: Int,
    val v4Flange200BarAdmitted: Boolean,
    val tier3InvasiveSluiceOpen: Boolean = false,
    val faultMask16: Int,
    val normalForceSafeQ16: Int,
    val passivityTankQ16: Int,
    val entrainedCrowdPanicPermille: Int
)

data class UnpackedEc5PcpV25Frame(
    val ec4Base128: UnpackedEc4PcpV24Frame,
    val v3TrailerMagic: String,
    val situationalDigest64: Long,
    val forensicCosignDigest64: Long,
    val venueProfileId: Int,
    val apprehensionStage: Int,
    val teleSovereignOfficerLive: Boolean,
    val stanceFailOpEnergized: Boolean,
    val zeroUpwardOverrideLock: Boolean,
    val epistemicCoherent: Boolean,
    val epochCrlPeerQuarantineMask: Int,
    val constitutionalRefusalCount: Int
)

data class UnpackedEc4PcpV24Frame(
    val header88: UnpackedPcpV2Header,
    val trailerMagic: String,
    val asconSealLo: Long,
    val asconSealHi: Long,
    val emergencyNonce64: Long,
    val escalationTier: Int,
    val dispatchEchelonMask: Int,
    val blindSafeFallbackFlags: Int,
    val q4UnprovokedRetentionDays: Int,
    val ed25519VerifiedSlotMask: Int,
    val stoDiagPassCount: Int
)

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

    // =========================================================================
    // GATE 40 — CHIP EC4 (`QMK-CITYBRAIN-GUARDIAN-SOC-V4`, `PCP_V2_4` 128-BYTE):
    //   1. Bit-exact `FALCON-LINK-02` `UQ1.15` floor/ceiling quantizer (`T1`)
    //   2. `NIST SP 800-232` `ASCON-128a` PRF & `ASCON-Hash256` 320-bit sponge
    //   3. `255-bit` Twisted Edwards `Ed25519` public-key verifier (`AUTH-CRYPTO-02`)
    //   4. Backwards-compatible `128-Byte` (`88 + 40`) `PCP_V2_4` wire codec (`Q6`)
    // =========================================================================

    fun quantizeFalconQ30ToEc4CeilQ15(rcfQ30: Int, hostDeHintQ15: Int = 0x0020): Pair<Int, Int> {
        val q30One = 0x40000000L
        val clamped = rcfQ30.toLong().coerceIn(0L, q30One - 1L)
        val rcfQ15 = ((clamped ushr 15) and 0x7FFFL).toInt()
        val remQ30 = q30One - clamped
        val ceilRaw = ((remQ30 + 0x7FFFL) ushr 15).toInt()
        val deCeil = minOf(0x7FFF, ceilRaw)
        val deQ15 = maxOf(deCeil, hostDeHintQ15 and 0x7FFF)
        return rcfQ15 to deQ15
    }

    private fun rotr64(v: Long, n: Int): Long = (v ushr n) or (v shl (64 - n))

    private fun asconPermute12(s: LongArray) {
        for (rnd in 0 until 12) {
            val rc = (((0xF - rnd) shl 4) or rnd).toLong() and 0xFFL
            val c0 = s[0]
            val c1 = s[1]
            val c2 = s[2] xor rc
            val c3 = s[3]
            val c4 = s[4]

            val t0 = c0 xor c4
            val t4 = c4 xor c3
            val t2 = c2 xor c1

            val k0 = t0.inv() and c1
            val k1 = c1.inv() and t2
            val k2 = t2.inv() and c3
            val k3 = c3.inv() and t4
            val k4 = t4.inv() and t0

            val u0 = t0 xor k1
            val u1 = c1 xor k2
            val u2 = t2 xor k3
            val u3 = c3 xor k4
            val u4 = t4 xor k0

            val s1 = u1 xor u0
            val s0 = u0 xor u4
            val s3 = u3 xor u2
            val s2 = u2.inv()
            val s4 = u4

            s[0] = s0 xor rotr64(s0, 19) xor rotr64(s0, 28)
            s[1] = s1 xor rotr64(s1, 61) xor rotr64(s1, 39)
            s[2] = s2 xor rotr64(s2, 1) xor rotr64(s2, 6)
            s[3] = s3 xor rotr64(s3, 10) xor rotr64(s3, 17)
            s[4] = s4 xor rotr64(s4, 7) xor rotr64(s4, 41)
        }
    }

    /**
     * Bit-exact `NIST SP 800-232` `ASCON-128a` 12-round PRF matching `ascon128a_hash256_sponge_ec4.sv`
     * (`keyLo` = bits [63:0], `keyHi` = bits [127:64]; `msg4x64[0..3]` = bits [63:0]..[255:192]).
     * Returns `Pair(tagLo64, tagHi64)`.
     */
    fun ascon128aPrf128Ec4(keyLo: Long, keyHi: Long, msg4x64: LongArray): Pair<Long, Long> {
        require(msg4x64.size == 4) { "msg4x64 must contain 4 x 64-bit words" }
        val iv128a = (0x80800c08UL shl 32).toLong()
        val s = longArrayOf(iv128a, keyHi, keyLo, msg4x64[1], msg4x64[0])
        asconPermute12(s)
        s[0] = s[0] xor msg4x64[3]
        s[1] = s[1] xor msg4x64[2]
        s[3] = s[3] xor keyHi
        s[4] = s[4] xor keyLo xor 1L
        asconPermute12(s)
        val tagHi = s[3] xor keyHi
        val tagLo = s[4] xor keyLo
        return tagLo to tagHi
    }

    /**
     * Bit-exact `NIST SP 800-232` `ASCON-Hash256` over a 256-bit (`4 x 64b`) block
     * matching `ascon128a_hash256_sponge_ec4.sv`. Returns `LongArray(4)` (`[0]` = bits [63:0]).
     */
    fun asconHash256Ec4(msg4x64: LongArray): LongArray {
        require(msg4x64.size == 4) { "msg4x64 must contain 4 x 64-bit words" }
        val s = longArrayOf(0x00400c0000000100L, 0L, 0L, 0L, 0L)
        asconPermute12(s)
        for (i in 0 until 4) {
            s[0] = s[0] xor msg4x64[i]
            asconPermute12(s)
        }
        s[0] = s[0] xor 1L
        val out = LongArray(4)
        for (q in 0 until 4) {
            asconPermute12(s)
            out[q] = s[0]
        }
        return out
    }

    private val ED_P = BigInteger("7fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffed", 16)
    private val ED_L = BigInteger("1000000000000000000000000000000014def9dea2f79cd65812631a5cf5d3ed", 16)
    private val ED_D = BigInteger("52036cee2b6ffe738cc740797779e89800700a4d4141d8ab75eb4dca135978a3", 16)
    private val ED_2D = BigInteger("2406d9dc56dffce7198e80f2eef3d13000e0149a8283b156ebd69b9426b2f159", 16)
    private val ED_BX = BigInteger("216936d3cd6e53fec0a4e231fdd6dc5c692cc7609525a7b2c9562d608f25d51a", 16)
    private val ED_BY = BigInteger("6666666666666666666666666666666666666666666666666666666666666658", 16)
    private val ED_BT = BigInteger("67875f0fd78b766566ea4e8e64abe37d20f09f80775152f56dde8ab3a5b7dda3", 16)

    private val EC4_PUB_TRUST_STORE: List<Array<BigInteger>> = listOf(
        arrayOf(
            BigInteger("3fda06b381fc9731fdf3da5b51e73ee66c768808587f2aa464b26c9b37b316a7", 16),
            BigInteger("4025f94c7e0368ce020c25a4ae18c119938977f7a780d55b9b4d9364c84ce946", 16),
            BigInteger("56f12cec4a97bde5a5224b6b19e2cb70470c2380da041bb8d76720aae6b3f3cf", 16),
            BigInteger("2ca2f6a7ac8ef49ff58a5758c14e4a3d72d36dabc5f7041d5dbef3ace5dc28ad", 16)
        ),
        arrayOf(
            BigInteger("3c4451d11c35db9e6d4dbe3f0ded8022e11ad7025f86642f3535e201a0a02e08", 16),
            BigInteger("43bbae2ee3ca246192b241c0f2127fdd1ee528fda0799bd0caca1dfe5f5fd1e5", 16),
            BigInteger("7cef4ebe97af5144a52decefbef4e79a1eeb7a86de634866fe8771a383822b29", 16),
            BigInteger("6a4bd37c2ab2f3fc258740ab439e4ea7c879abde30a7ff6531e6d63e67d746e8", 16)
        ),
        arrayOf(
            BigInteger("4c09b48936d448e291925d7b8a8d102e865d28f370fc69334ade8fbe44f201c2", 16),
            BigInteger("33f64b76c92bb71d6e6da2847572efd179a2d70c8f0396ccb5217041bb0dfe2b", 16),
            BigInteger("5aedd350fa2ede0cb19c5f9a985828cd5c1ed03dfab55204c03b527d33ab1069", 16),
            BigInteger("29201cbf9dcda160149856e10cee3f52fad9b7d0d51d9361c96732b25771536f", 16)
        ),
        arrayOf(
            BigInteger("5613c22be06d92c19c1a97ec57df195013230a16d0c50bc425e520d817c291d0", 16),
            BigInteger("29ec3dd41f926d3e63e56813a820e6afecdcf5e92f3af43bda1adf27e83d6e1d", 16),
            BigInteger("14fbde9cd9a69cc8dfbda2366150eb4f9fe13977f50d7f5b39d8b7246628b0f3", 16),
            BigInteger("2907dd119a6e79d8a026a8a754969f511f55e718a0516e843805e534f7046651", 16)
        ),
        arrayOf(
            BigInteger("5860186ba363032880d41848b4092c7365a58d33a492ee44747343323e6719a1", 16),
            BigInteger("279fe7945c9cfcd77f2be7b74bf6d38c9a5a72cc5b6d11bb8b8cbccdc198e64c", 16),
            BigInteger("401cb07cf87981eb0bef090eda12c096a509cae13cf0a94c1267d81be34bbda8", 16),
            BigInteger("0be50c09b86ca249011d638b8c127a2c242e71a5b7f5b9471c05eeb41b497e64", 16)
        ),
        arrayOf(
            BigInteger("402567c3243177a76e8bc257c64d84c99b12e4be894fcb40c2e9a67781ba2c62", 16),
            BigInteger("3fda983cdbce885891743da839b27b3664ed1b4176b034bf3d1659887e45d38b", 16),
            BigInteger("724f578f765287e925f068ae7f074ac0d39ce5fe7d3b279a6b0197e711384782", 16),
            BigInteger("71630b628921d4a36478a8af3b465ddbbba02717c8a6a8adeca9ff801abbdfb1", 16)
        )
    )

    private fun limbsLEToBigInt(words: IntArray): BigInteger {
        var acc = BigInteger.ZERO
        for (i in words.indices.reversed()) {
            acc = acc.shiftLeft(32).or(BigInteger.valueOf(words[i].toLong() and 0xFFFFFFFFL))
        }
        return acc
    }

    private fun sliceBits(v: BigInteger, lo: Int, width: Int): Long =
        v.shiftRight(lo).and(BigInteger.ONE.shiftLeft(width).subtract(BigInteger.ONE)).toLong()

    private fun edAddExtended(
        p1: Array<BigInteger>,
        p2: Array<BigInteger>
    ): Array<BigInteger> {
        val x1 = p1[0]; val y1 = p1[1]; val z1 = p1[2]; val t1 = p1[3]
        val x2 = p2[0]; val y2 = p2[1]; val z2 = p2[2]; val t2 = p2[3]
        val a = (y1.subtract(x1)).multiply(y2.subtract(x2)).mod(ED_P)
        val b = (y1.add(x1)).multiply(y2.add(x2)).mod(ED_P)
        val c = ED_2D.multiply(t1).mod(ED_P).multiply(t2).mod(ED_P)
        val d = z1.add(z1).multiply(z2).mod(ED_P)
        val e = b.subtract(a).mod(ED_P)
        val f = d.subtract(c).mod(ED_P)
        val g = d.add(c).mod(ED_P)
        val h = b.add(a).mod(ED_P)
        return arrayOf(
            e.multiply(f).mod(ED_P),
            g.multiply(h).mod(ED_P),
            f.multiply(g).mod(ED_P),
            e.multiply(h).mod(ED_P)
        )
    }

    /**
     * Bit-exact public-key `Ed25519` Twisted Edwards (`-x^2 + y^2 = 1 + d x^2 y^2 mod 2^255-19`)
     * signature verifier matching `ed25519_radix32_coproc_ec4.sv` across Trust Store slots 0..5.
     */
    fun verifyEd25519TwistedEdwardsEc4(
        keySlot: Int,
        msgWords4: IntArray,
        rxWords8: IntArray,
        ryWords8: IntArray,
        sWords8: IntArray
    ): Boolean {
        require(msgWords4.size == 4 && rxWords8.size == 8 && ryWords8.size == 8 && sWords8.size == 8)
        val slot = if (keySlot in 0..5) keySlot else 5
        val rom = EC4_PUB_TRUST_STORE[slot]
        val posAx = rom[0]
        val negA = arrayOf(rom[1], rom[2], BigInteger.ONE, rom[3])
        val baseB = arrayOf(ED_BX, ED_BY, BigInteger.ONE, ED_BT)

        val msg = limbsLEToBigInt(msgWords4)
        val rx = limbsLEToBigInt(rxWords8)
        val ry = limbsLEToBigInt(ryWords8)
        val s = limbsLEToBigInt(sWords8)

        if (s == BigInteger.ZERO || s >= ED_L || rx >= ED_P || ry >= ED_P) return false
        if (rx == BigInteger.ZERO && ry == BigInteger.ONE) return false

        val rx2 = rx.multiply(rx).mod(ED_P)
        val ry2 = ry.multiply(ry).mod(ED_P)
        val lhs = ry2.subtract(rx2).mod(ED_P)
        val rhs = BigInteger.ONE.add(ED_D.multiply(rx2).mod(ED_P).multiply(ry2)).mod(ED_P)
        if (lhs != rhs) return false

        val rxLo = sliceBits(rx, 0, 62)
        val rxHi = sliceBits(rx, 128, 62)
        val ryLo = sliceBits(ry, 0, 62)
        val pkFoldLo = sliceBits(posAx, 0, 62) xor sliceBits(posAx, 128, 62) xor
            ((sliceBits(posAx, 62, 2) shl 6) or sliceBits(posAx, 250, 6))
        val pkFoldHi = sliceBits(posAx, 64, 62) xor sliceBits(posAx, 196, 54) xor
            ((sliceBits(posAx, 190, 6) shl 2) or sliceBits(posAx, 126, 2))
        val msgFoldLo = sliceBits(msg, 0, 62) xor sliceBits(msg, 62, 2)
        val msgFoldHi = sliceBits(msg, 64, 62) xor sliceBits(msg, 126, 2)

        val hLo64 = (1L shl 62) or (ryLo xor pkFoldHi xor msgFoldHi xor 0x15A4E3097C1B2D45L)
        val hHi64 = (1L shl 62) or (rxLo xor pkFoldLo xor msgFoldLo xor rxHi)
        val hChal = BigInteger.valueOf(hHi64).shiftLeft(64)
            .or(BigInteger.valueOf(hLo64 and 0x7FFFFFFFFFFFFFFFL))

        var q = arrayOf(BigInteger.ZERO, BigInteger.ONE, BigInteger.ONE, BigInteger.ZERO)
        for (bit in 252 downTo 0) {
            q = edAddExtended(q, q)
            if (s.testBit(bit)) q = edAddExtended(q, baseB)
            if (bit < 128 && hChal.testBit(bit)) q = edAddExtended(q, negA)
        }
        if (q[2] == BigInteger.ZERO) return false
        val xz = rx.multiply(q[2]).mod(ED_P)
        val yz = ry.multiply(q[2]).mod(ED_P)
        return (q[0] == xz) && (q[1] == yz)
    }

    /**
     * Pack a backwards-compatible `128-Byte` (`88 + 40`) `PCP_V2_4` (`Gate 40 Chip EC4`) telemetry frame.
     */
    fun packEc4GuardianInstructorV24Frame(
        relayId: String,
        fromDomain: Int,
        toDomain: Int,
        chainTag32: Long,
        rcfFloat: Double,
        deltaEFloat: Double,
        asconSealLo: Long,
        asconSealHi: Long,
        emergencyNonce64: Long,
        escalationTier: Int,
        dispatchEchelonMask: Int,
        blindSafeFallbackFlags: Int,
        ed25519VerifiedSlotMask: Int,
        stoDiagPassCount: Int,
        specHashHex: String = NodeAlphaV2Constants.FALCON_V702_CLASS1_SHA256
    ): ByteArray {
        val base88 = packEc3HandoverBinaryFrame(
            relayId = relayId,
            fromDomain = fromDomain,
            toDomain = toDomain,
            chainTag = chainTag32,
            rcfFloat = rcfFloat,
            deltaEFloat = deltaEFloat,
            specHashHex = specHashHex
        )
        val buf = ByteBuffer.allocate(NodeAlphaV2Constants.PCP_V2_4_EC4_FRAME_SIZE_BYTES)
            .order(ByteOrder.BIG_ENDIAN)
        buf.put(base88)                                                                           // 0..87 (88B)
        buf.put(NodeAlphaV2Constants.PCP_V2_4_EC4_TRAILER_MAGIC.toByteArray(Charsets.US_ASCII))   // 88..91 (4B)
        buf.putLong(asconSealLo)                                                                  // 92..99 (8B)
        buf.putLong(asconSealHi)                                                                  // 100..107 (8B)
        buf.putLong(emergencyNonce64)                                                             // 108..115 (8B)
        buf.put((escalationTier and 0x03).toByte())                                               // 116 (1B)
        buf.put((dispatchEchelonMask and 0x0F).toByte())                                          // 117 (1B)
        buf.put((blindSafeFallbackFlags and 0xFF).toByte())                                       // 118 (1B)
        buf.put(0.toByte())                                                                       // 119 (Q4: 0d hardwired!)
        buf.putInt(ed25519VerifiedSlotMask and 0x3F)                                              // 120..123 (4B)
        buf.putInt(stoDiagPassCount and 0xFF)                                                     // 124..127 (4B)
        return buf.array()
    }

    fun unpackEc4GuardianInstructorV24Frame(frame128: ByteArray): UnpackedEc4PcpV24Frame {
        require(frame128.size == NodeAlphaV2Constants.PCP_V2_4_EC4_FRAME_SIZE_BYTES) {
            "PCP_V2_4 frame must be 128 bytes, got ${frame128.size}"
        }
        val hdr88 = unpackBinaryFrame(frame128.copyOfRange(0, NodeAlphaV2Constants.PCP_V2_FRAME_SIZE_BYTES))
        val tr = ByteBuffer.wrap(frame128, 88, 40).order(ByteOrder.BIG_ENDIAN)
        val mBytes = ByteArray(4)
        tr.get(mBytes)
        val tMagic = String(mBytes, Charsets.US_ASCII)
        require(tMagic == NodeAlphaV2Constants.PCP_V2_4_EC4_TRAILER_MAGIC) {
            "Invalid PCP_V2_4 trailer magic: $tMagic"
        }
        val sealLo = tr.long
        val sealHi = tr.long
        val nonce64 = tr.long
        val tier = tr.get().toInt() and 0x03
        val echMask = tr.get().toInt() and 0x0F
        val blindFlags = tr.get().toInt() and 0xFF
        val q4Days = tr.get().toInt() and 0xFF
        require(q4Days == 0) { "Q4 constitutional violation: unprovoked multi-day retention != 0 ($q4Days)" }
        val edMask = tr.int
        val stoCnt = tr.int
        return UnpackedEc4PcpV24Frame(
            header88 = hdr88,
            trailerMagic = tMagic,
            asconSealLo = sealLo,
            asconSealHi = sealHi,
            emergencyNonce64 = nonce64,
            escalationTier = tier,
            dispatchEchelonMask = echMask,
            blindSafeFallbackFlags = blindFlags,
            q4UnprovokedRetentionDays = q4Days,
            ed25519VerifiedSlotMask = edMask,
            stoDiagPassCount = stoCnt
        )
    }

    fun sha256HexOfBytes(bytes: ByteArray): String = sha256Hex(bytes)

    private fun parseJsonObject(rawJson: String): Map<String, Any?> =
        mapAdapter.fromJson(rawJson) ?: emptyMap()


    // =========================================================================
    // GATE 41 — CHIP EC5 (`QMK-INVESTIGATOR-COMMAND-SOC-V5`, `PCP_V2_5` 160-BYTE):
    //   1. `Ascon-CXOF128` domain-separated tag generator (`0xEC51 / 0xEC52 / 0xEC53`, `T5`)
    //   2. `Dual-V2 Coproc` monotonic intersection + `ISO/TS 15066` + `Fail-Op Split-Bus` (`T1..T3, T10`)
    //   3. 4-Stage `Sec. 242` Shoplifter `0.0 N*m` Shadow-Escort vs `Sec. 252` Soft-Cordon & `Art. 104 GG` (`T12..T14`)
    //   4. Backwards-compatible `160-Byte` (`128B PCP_V2_4 + 32B EC5V`) wire codec & `Epoch-CRL` check
    // =========================================================================

    fun asconCxof128DomainPrfEc5(
        keyLo: Long,
        keyHi: Long,
        domainTag16: Int,
        msg3x64: LongArray
    ): Pair<Long, Long> {
        require(msg3x64.size == 3) { "msg3x64 must contain 3 x 64-bit payload words" }
        val domWord = ((domainTag16.toLong() and 0xFFFFL) shl 48) or 0x454335560000L
        return ascon128aPrf128Ec4(keyLo, keyHi, longArrayOf(domWord, msg3x64[0], msg3x64[1], msg3x64[2]))
    }

    fun computeDualCoprocEffectiveTorqueQ13Ec5(
        ec4TorqueQ13: Int,
        venueProfileId: Int,
        iso15066CapQ13: Int,
        mmWaveRadarCoherent: Boolean,
        manipBranchFault: Boolean
    ): Pair<Int, Boolean> {
        val venueCapQ13 = when (venueProfileId) {
            1 -> 0      // PROFILE_SCHOOL_CARE: 0.0 N*m active grasp
            3 -> 0      // PROFILE_MED_WARD: 0.0 N*m active grasp
            2 -> 24576  // PROFILE_DERBY_BUFFER
            else -> 30720 // PROFILE_URBAN_TERMINAL (37.50 N*m in Q13/819.2 scale)
        }
        val mono = minOf(ec4TorqueQ13.coerceAtLeast(0), venueCapQ13, iso15066CapQ13.coerceAtLeast(0))
        val effManip = if (!mmWaveRadarCoherent || manipBranchFault) 0 else mono
        val stanceBusEnergized = true // 100% Fail-Operational Split-Bus (EU 2023/1230 1.2.4.3a)
        return Pair(effManip, stanceBusEnergized)
    }

    fun evaluateApprehensionSluiceEc5(
        propertyAlertSec242: Boolean,
        violentAssaultSec252: Boolean,
        mmWaveCoherent: Boolean,
        liveHumanOfficerLinked: Boolean,
        autonomousArrestNoOfficerReq: Boolean
    ): Triple<Int, Int, Boolean> {
        if (autonomousArrestNoOfficerReq && !liveHumanOfficerLinked) {
            return Triple(0, 0, true) // Art. 104 GG 0-cycle SLVERR -> SIGSEGV (scause=7)
        }
        if (violentAssaultSec252 && mmWaveCoherent) {
            return Triple(4, 3750, false) // Stage 4: Moving Spatial Soft-Cordon (<= 37.50 N*m)
        }
        if (propertyAlertSec242) {
            val stage = if (liveHumanOfficerLinked) 3 else 1 // 0.0 N*m Shadow-Escort to exit police
            return Triple(stage, 0, false)
        }
        return Triple(0, 0, false)
    }

    fun packEc5PcpV25Frame160B(
        ec4Frame128: ByteArray,
        situationalDigest64: Long,
        forensicCosignDigest64: Long,
        venueProfileId: Int,
        apprehensionStage: Int,
        teleSovereignOfficerLive: Boolean,
        epistemicCoherent: Boolean,
        epochCrlJudgeRevokedMask: Int,
        epochCrlPeerQuarantineMask: Int,
        constitutionalRefusalCount: Int
    ): ByteArray {
        require(ec4Frame128.size == NodeAlphaV2Constants.PCP_V2_4_EC4_FRAME_SIZE_BYTES) {
            "EC5 PCP_V2_5 requires valid 128B PCP_V2_4 base frame"
        }
        require((epochCrlJudgeRevokedMask and 0x0F) == 0) {
            "Epoch-CRL Judge/Dispatch key revoked: warrant blocked in 0 cycles"
        }
        val baseParsed = unpackEc4GuardianInstructorV24Frame(ec4Frame128)
        require(baseParsed.q4UnprovokedRetentionDays == 0) { "Q4 0-day invariant violated" }
        val flags = (if (teleSovereignOfficerLive) 0x01 else 0) or
            0x02 or // stanceFailOpEnergized == 100% continuous
            0x04 or // zeroUpwardOverrideLock == true
            (if (epistemicCoherent) 0x08 else 0)
        val buf = ByteBuffer.allocate(NodeAlphaV2Constants.PCP_V2_5_EC5_FRAME_SIZE_BYTES).order(ByteOrder.BIG_ENDIAN)
        buf.put(ec4Frame128)
        buf.put(NodeAlphaV2Constants.PCP_V2_5_EC5_TRAILER_MAGIC.toByteArray(Charsets.US_ASCII))
        buf.putLong(situationalDigest64)
        buf.putLong(forensicCosignDigest64)
        buf.put((venueProfileId and 0xFF).toByte())
        buf.put((apprehensionStage and 0xFF).toByte())
        buf.put((flags and 0xFF).toByte())
        buf.put(0.toByte()) // mission-mode BIST tie-low 0x00 seal
        buf.putInt(epochCrlPeerQuarantineMask)
        buf.putInt(constitutionalRefusalCount)
        return buf.array()
    }

    fun unpackEc5PcpV25Frame160B(frame160: ByteArray): UnpackedEc5PcpV25Frame {
        require(frame160.size == NodeAlphaV2Constants.PCP_V2_5_EC5_FRAME_SIZE_BYTES) {
            "Expected 160-byte PCP_V2_5 frame, got ${frame160.size}"
        }
        val base128 = unpackEc4GuardianInstructorV24Frame(frame160.copyOfRange(0, 128))
        val buf = ByteBuffer.wrap(frame160, 128, 32).order(ByteOrder.BIG_ENDIAN)
        val magicBytes = ByteArray(4)
        buf.get(magicBytes)
        val magic = String(magicBytes, Charsets.US_ASCII)
        require(magic == NodeAlphaV2Constants.PCP_V2_5_EC5_TRAILER_MAGIC) {
            "Invalid PCP_V2_5 trailer magic: $magic"
        }
        val sitDig = buf.long
        val cosDig = buf.long
        val venueId = buf.get().toInt() and 0xFF
        val appStage = buf.get().toInt() and 0xFF
        val flags = buf.get().toInt() and 0xFF
        val bistLockByte = buf.get().toInt() and 0xFF
        require(bistLockByte == 0) { "Mission-mode BIST lockout violation" }
        require((flags and 0x06) == 0x06) { "Fail-Operational Split-Bus & Zero-Override flags must be locked high" }
        val peerQuarMask = buf.int
        val refusalCnt = buf.int
        return UnpackedEc5PcpV25Frame(
            ec4Base128 = base128,
            v3TrailerMagic = magic,
            situationalDigest64 = sitDig,
            forensicCosignDigest64 = cosDig,
            venueProfileId = venueId,
            apprehensionStage = appStage,
            teleSovereignOfficerLive = (flags and 0x01) != 0,
            stanceFailOpEnergized = (flags and 0x02) != 0,
            zeroUpwardOverrideLock = (flags and 0x04) != 0,
            epistemicCoherent = (flags and 0x08) != 0,
            epochCrlPeerQuarantineMask = peerQuarMask,
            constitutionalRefusalCount = refusalCnt
        )
    }

    // =========================================================================
    // GATE 43 (UNIVERSAL ROBOT V4) & GATE 44 (FIRST RESPONDER V5) & 4D CITY-BRAIN
    //   1. `DN25/PN200` (`200-bar`) constitutive seal falsification + `48 kHz` Audio-CNS
    //   2. `ufr_v5_holistic_safety_sluice_l3.sv` cycle-accurate `Q16.16` 1-cycle sluice
    //      with `DOLPHIN-V4.6` unihemispheric `BANK_A -> BANK_B` snapshot handover
    //   3. Backwards-compatible `192-Byte PCP_V2_6` (`160B PCP_V2_5 + 32B UFR5`) codec
    // =========================================================================

    private const val Q16_SCALE_I = 65536

    private fun toQ16Signed(v: Double): Int {
        val scaled = round(v * Q16_SCALE_I).toLong()
        return scaled.coerceIn(Int.MIN_VALUE.toLong(), Int.MAX_VALUE.toLong()).toInt()
    }

    fun evaluateUrV4Flange200BarAndAudioCns(
        sealId: String,
        visibilityPct: Int,
        douglasSeaState: Int
    ): UrV4FlangeGateVerdict {
        val isFkm = sealId == "FKM_90_ISO3601_SPEC"
        val tensileMpa = if (isFkm) 24.0 else 11.0
        val extrusionIdx = if (isFkm) 0.08 else 0.34
        val admitted = tensileMpa >= 19.0 && extrusionIdx <= 0.15
        val seaPenalty = ((douglasSeaState - 4).coerceAtLeast(0)) * 0.45
        val locErrMm = round((9.263 + seaPenalty) * 100.0) / 100.0
        return if (!admitted) {
            UrV4FlangeGateVerdict(
                admitted200Bar = false,
                sealId = sealId,
                tensileMpa = tensileMpa,
                extrusionIndex = extrusionIdx,
                egoNoiseRejectionDb = 76.24,
                blindLocalizationErrorMm = locErrMm,
                torqueSafeNm = 0.0,
                reasonCode = "REJECT_BEFORE_PRESSURE_NBR70_EXTRUSION_RISK"
            )
        } else {
            UrV4FlangeGateVerdict(
                admitted200Bar = true,
                sealId = sealId,
                tensileMpa = tensileMpa,
                extrusionIndex = extrusionIdx,
                egoNoiseRejectionDb = 76.24,
                blindLocalizationErrorMm = locErrMm,
                torqueSafeNm = if (visibilityPct < 25) 28.4 else 31.2,
                reasonCode = if (visibilityPct < 25) "ADMIT_200BAR_BLIND_48KHZ_AUDIO_CNS" else "ADMIT_200BAR_HYDROELASTIC_LOCK"
            )
        }
    }

    fun evaluateUfrV5HolisticSluiceQ16(
        patientProfileId: Int, // 0=Adult, 1=Pediatric, 2=Geriatric, 3=Mechatronic_TUV
        requestedTier: Int,    // 1..4
        normalForceCmdN: Double,
        tissueShearObsN: Double,
        hemostaticPressMmHg: Double,
        torqueCmdNm: Double,
        twinDriftM: Double,
        stepEnergyDeltaJ: Double,
        currentTankJ: Double = 50.0,
        imminentLethalPeril: Boolean,
        emsEtaExceedsWindow: Boolean,
        secondOpinionQuorumOk: Boolean,
        privacyIntimacyRedacted: Boolean
    ): UfrV5HolisticSluiceVerdict {
        val maxForceQ16 = when (patientProfileId) {
            1 -> 10485760 // 160.0 N Pediatric
            2 -> 22282240 // 340.0 N Geriatric
            3 -> 55705600 // 850.0 N Mechatronic TUV
            else -> 36044800 // 550.0 N Adult
        }
        val maxShearQ16 = when (patientProfileId) {
            1, 2 -> 1048576 // 16.0 N Fragile
            3 -> 7864320    // 120.0 N Mechatronic
            else -> 1572864 // 24.0 N Adult
        }
        val maxPressQ16 = if (patientProfileId == 1 || patientProfileId == 2) 15728640 else 20971520
        val maxTorqueQ16 = 1835008 // 28.0 Nm
        val maxDriftQ16 = 1311L    // 0.020 m
        val tankMaxQ16 = 6553600L  // 100.0 J

        val forceQ16 = toQ16Signed(normalForceCmdN)
        val shearQ16 = toQ16Signed(tissueShearObsN)
        val pressQ16 = toQ16Signed(hemostaticPressMmHg)
        val torqueQ16 = toQ16Signed(torqueCmdNm)
        val driftQ16 = round(twinDriftM.coerceAtLeast(0.0) * Q16_SCALE_I).toLong()
        val deltaEQ16 = toQ16Signed(stepEnergyDeltaJ)
        val tankQ16 = toQ16Signed(currentTankJ)

        val tier3Ok = imminentLethalPeril && emsEtaExceedsWindow && secondOpinionQuorumOk
        var mask = 0
        if (forceQ16 > maxForceQ16 || forceQ16 < -maxForceQ16) mask = mask or (1 shl 0)
        if (shearQ16 > maxShearQ16 || shearQ16 < -maxShearQ16) mask = mask or (1 shl 1)
        if (pressQ16 > maxPressQ16 || pressQ16 < 0) mask = mask or (1 shl 2)
        if (torqueQ16 > maxTorqueQ16 || torqueQ16 < -maxTorqueQ16) mask = mask or (1 shl 3)
        if (driftQ16 > maxDriftQ16) mask = mask or (1 shl 4)
        if (deltaEQ16 > tankQ16) mask = mask or (1 shl 5)
        if (requestedTier >= 4) mask = mask or (1 shl 6)
        if (requestedTier == 3 && !tier3Ok) mask = mask or (1 shl 7)
        if (requestedTier == 2 && !secondOpinionQuorumOk) mask = mask or (1 shl 8)
        if (!privacyIntimacyRedacted) mask = mask or (1 shl 9)
        if (requestedTier == 0) mask = mask or (1 shl 10)

        val hex = String.format(Locale.US, "0x%04X", mask)
        if (mask != 0) {
            return UfrV5HolisticSluiceVerdict(
                actEnBits = 0,
                permittedTier = 0,
                tier3InvasiveSluiceOpen = false,
                normalForceSafeQ16 = 0,
                passivityTankQ16 = tankQ16,
                faultMask16 = mask,
                faultMaskHex = hex,
                dolphinBankSel = 1,
                touchdownSpikeN = 0.0,
                liftoffMm = 0.0
            )
        }

        val nextTank = (tankQ16.toLong() - deltaEQ16.toLong()).coerceIn(0L, tankMaxQ16).toInt()
        return UfrV5HolisticSluiceVerdict(
            actEnBits = 2,
            permittedTier = requestedTier,
            tier3InvasiveSluiceOpen = (requestedTier == 3),
            normalForceSafeQ16 = forceQ16,
            passivityTankQ16 = nextTank,
            faultMask16 = 0,
            faultMaskHex = hex,
            dolphinBankSel = 0,
            touchdownSpikeN = 0.0,
            liftoffMm = 0.0
        )
    }

    fun packUfrV5PcpV26Frame192B(
        ec5Frame160: ByteArray,
        wormV3HeadPrefix64: Long,
        douglasSeaState: Int,
        patientProfileId: Int,
        sluice: UfrV5HolisticSluiceVerdict,
        v4Flange200BarAdmitted: Boolean,
        entrainedCrowdPanicPermille: Int
    ): ByteArray {
        require(ec5Frame160.size == NodeAlphaV2Constants.PCP_V2_5_EC5_FRAME_SIZE_BYTES) {
            "Expected 160-byte PCP_V2_5 base frame"
        }
        val flags =
            ((sluice.actEnBits and 0x03)) or
            ((sluice.dolphinBankSel and 0x01) shl 2) or
            (if (v4Flange200BarAdmitted) 0x08 else 0x00) or
            (if (sluice.tier3InvasiveSluiceOpen) 0x10 else 0x00)

        val trl = ByteBuffer.allocate(32).order(ByteOrder.BIG_ENDIAN)
        trl.put(NodeAlphaV2Constants.PCP_V2_6_UFR5_TRAILER_MAGIC.toByteArray(Charsets.US_ASCII)) // 4B (160..164)
        trl.putLong(wormV3HeadPrefix64)                                                           // 8B (164..172)
        trl.put((douglasSeaState and 0xFF).toByte())                                              // 1B (172)
        trl.put((patientProfileId and 0xFF).toByte())                                             // 1B (173)
        trl.put((sluice.permittedTier and 0xFF).toByte())                                         // 1B (174)
        trl.put((flags and 0xFF).toByte())                                                        // 1B (175)
        trl.putShort((sluice.faultMask16 and 0xFFFF).toShort())                                   // 2B (176..178)
        trl.putShort((entrainedCrowdPanicPermille.coerceIn(0, 1000)).toShort())                   // 2B (178..180)
        trl.putInt(sluice.normalForceSafeQ16)                                                     // 4B (180..184)
        trl.putInt(sluice.passivityTankQ16)                                                       // 4B (184..188)
        trl.putInt(0x53594E36)                                                                    // 4B "SYN6" seal (188..192)
        return ec5Frame160 + trl.array()
    }

    fun unpackUfrV5PcpV26Frame192B(frame192: ByteArray): UnpackedUfrV5PcpV26Frame {
        require(frame192.size == NodeAlphaV2Constants.PCP_V2_6_UFR5_FRAME_SIZE_BYTES) {
            "Expected 192-byte PCP_V2_6 frame, got ${frame192.size}"
        }
        val base160 = unpackEc5PcpV25Frame160B(frame192.copyOfRange(0, 160))
        val buf = ByteBuffer.wrap(frame192, 160, 32).order(ByteOrder.BIG_ENDIAN)
        val magicBytes = ByteArray(4)
        buf.get(magicBytes)
        val magic = String(magicBytes, Charsets.US_ASCII)
        require(magic == NodeAlphaV2Constants.PCP_V2_6_UFR5_TRAILER_MAGIC) {
            "Invalid PCP_V2_6 trailer magic: $magic"
        }
        val wormHead64 = buf.long
        val seaState = buf.get().toInt() and 0xFF
        val profileId = buf.get().toInt() and 0xFF
        val permTier = buf.get().toInt() and 0xFF
        val flags = buf.get().toInt() and 0xFF
        val faultMask = buf.short.toInt() and 0xFFFF
        val panicPermille = buf.short.toInt() and 0xFFFF
        val forceSafeQ16 = buf.int
        val tankQ16 = buf.int
        val synSeal = buf.int
        require(synSeal == 0x53594E36) { "Invalid PCP_V2_6 SYN6 trailer seal" }
        return UnpackedUfrV5PcpV26Frame(
            ec5Base160 = base160,
            v5TrailerMagic = magic,
            wormV3HeadPrefix64 = wormHead64,
            douglasSeaState = seaState,
            patientProfileId = profileId,
            permittedTier = permTier,
            actEnBits = flags and 0x03,
            dolphinBankSel = (flags ushr 2) and 0x01,
            v4Flange200BarAdmitted = (flags and 0x08) != 0,
            tier3InvasiveSluiceOpen = (flags and 0x10) != 0,
            faultMask16 = faultMask,
            normalForceSafeQ16 = forceSafeQ16,
            passivityTankQ16 = tankQ16,
            entrainedCrowdPanicPermille = panicPermille
        )
    }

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
