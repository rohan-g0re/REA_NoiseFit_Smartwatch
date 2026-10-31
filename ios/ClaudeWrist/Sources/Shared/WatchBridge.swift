import Foundation
import Combine

#if canImport(CreekSDK)
import CreekSDK
#endif

enum WatchConnectionState: Equatable {
    case idle
    case initializing
    case scanning
    case binding
    case connected(deviceName: String)
    case disconnected
    case failed(String)

    var label: String {
        switch self {
        case .idle: return "Not started"
        case .initializing: return "Starting watch SDK…"
        case .scanning: return "Scanning for watch…"
        case .binding: return "Connecting to watch…"
        case .connected(let name): return "Connected to \(name)"
        case .disconnected: return "Disconnected"
        case .failed(let reason): return reason
        }
    }
}

@MainActor
protocol WatchBridge: AnyObject {
    var state: WatchConnectionState { get }
    var statePublisher: AnyPublisher<WatchConnectionState, Never> { get }
    func start() async
    func scanAndBind() async throws
    func connectBound() async throws
    func pushNotification(_ snapshot: UsageSnapshot) async throws
    func pushDialImage(_ png: Data, name: String) async throws
    func disconnect()
}

extension WatchBridge {
    /// Codex's original single-call dial API, kept as a convenience.
    func publishDial(_ imageData: Data) async throws {
        try await pushDialImage(imageData, name: "claude_usage")
    }
}

@MainActor
final class PreviewWatchBridge: WatchBridge, ObservableObject {
    @Published private(set) var state: WatchConnectionState = .idle

    var statePublisher: AnyPublisher<WatchConnectionState, Never> {
        $state.eraseToAnyPublisher()
    }

    func start() async {
        state = .connected(deviceName: "Preview watch")
    }

    func scanAndBind() async throws {
        state = .scanning
        state = .binding
        state = .connected(deviceName: "Preview watch")
    }

    func connectBound() async throws {
        state = .connected(deviceName: "Preview watch")
    }

    /// Same path as the device build: a local notification (ANCS would mirror it).
    func pushNotification(_ snapshot: UsageSnapshot) async throws {
        try await NotificationHelper.postUsage(snapshot)
    }

    func pushDialImage(_ png: Data, name: String) async throws {
        guard !png.isEmpty else { throw WatchBridgeError.emptyDial }
        guard case .connected = state else { throw WatchBridgeError.notConnected }
    }

    func disconnect() {
        state = .disconnected
    }
}

enum WatchBridgeError: LocalizedError {
    case unavailable
    case emptyDial
    case notConnected
    case noBoundDevice
    case noDeviceFound
    case connectionRefused
    case bindFailed

    var errorDescription: String? {
        switch self {
        case .unavailable: return "The CreekSDK watch bridge is unavailable."
        case .emptyDial: return "The generated dial image was empty."
        case .notConnected: return "The watch is not connected."
        case .noBoundDevice: return "No bound watch found. Unbind it in NoiseFit, then use Connect to bind here."
        case .noDeviceFound: return "No watch found while scanning. Keep it awake and close to the phone."
        case .connectionRefused: return "The watch refused the connection."
        case .bindFailed: return "Binding failed. Unbind the watch in NoiseFit (or put it on the charger) and retry."
        }
    }
}

/// Guards one-shot continuations against SDK callbacks that fire more than once
/// (e.g. `connect(id:connect:)` stores its callback and reuses it on later state changes).
private final class OneShot {
    private var fired = false

    func claim() -> Bool {
        if fired { return false }
        fired = true
        return true
    }
}

#if canImport(CreekSDK)
/// CreekSDK boundary. SDK-specific calls stay here so the SwiftUI app can use
/// the same bridge contract in previews and in the device build.
/// Signatures checked against CreekSDK HEAD 085d919 (CreekSDKExtension.swift); the pod is tag 0.1.91.
@MainActor
final class CreekWatchBridge: WatchBridge, ObservableObject {
    @Published private(set) var state: WatchConnectionState = .idle

    var statePublisher: AnyPublisher<WatchConnectionState, Never> {
        $state.eraseToAnyPublisher()
    }

    private let sdk = CreekInterFace.instance
    private let keyId = "L9z6xGit93O8rmFN2"
    private let publicKey = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAooLJ1knpZ4P3J5U158kUxjKnhj0hgt11ZIXfV/F8q+ku9uGRGL+4WuGrM1MfX1+1aqQNnCDYp57ioprm+4w7uvYwyz4j7JCutRVMm5BwbfruFfR8KwsL9z6xGit93O8rmFN2hkuUFxZSLiBBJiuhe+wtrDIPBov8QaNso/U0GrrDDgoh+R3p8fUQ3duMuL0I9pxW/sphVZOQbdNafti0AEdqJIwoQ5GSSGr0XKkHFk1kep9CifouWnHjoMqTMagDyaj07NSY2A4mxSn4S3e5L25NuJj80UcguDU6WxnZW5j9GC42BpmqA+Kcu54GqkXAF383tJHYiSXZtAFl80/bxQIDAQAB"

    private var isInitialized = false
    private var deviceName = "Noise watch"

    /// setupInit -> initSDK (stock auto-connect on) -> initGlobalConfig -> listenDeviceState.
    func start() async {
        guard !isInitialized else { return }
        state = .initializing
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
            let once = OneShot()
            // VERIFY on Mac: `completed` fires once the Flutter channel is ready; if it never
            // fires, start() hangs here (seen as "Starting watch SDK…" forever).
            sdk.setupInit { [weak self] in
                guard once.claim() else { return }
                guard let self else {
                    continuation.resume()
                    return
                }
                self.sdk.initSDK(type: .none, cancelAutoConnect: .auto)
                self.sdk.initGlobalConfig(keyId: self.keyId, publicKey: self.publicKey)
                self.sdk.listenDeviceState { [weak self] status, name in
                    Task { @MainActor in self?.handleDeviceState(status, name: name) }
                }
                continuation.resume()
            }
        }
        isInitialized = true
        if state == .initializing { state = .disconnected }
    }

    /// Reconnects to a watch this app already bound (getBindDevice -> connect).
    func connectBound() async throws {
        await start()
        state = .binding
        do {
            let id: String = try await withCheckedThrowingContinuation { continuation in
                let once = OneShot()
                sdk.getBindDevice { devices in
                    guard once.claim() else { return }
                    // VERIFY on Mac: ScanDeviceModel shape. Docs use `model.device?.id`; the
                    // getBindDevice doc also mentions `lastBind` (prefer that entry if present).
                    if let id = devices.first?.device?.id, !id.isEmpty {
                        continuation.resume(returning: id)
                    } else {
                        continuation.resume(throwing: WatchBridgeError.noBoundDevice)
                    }
                }
            }
            try await connect(id: id)
            state = .connected(deviceName: deviceName)
        } catch {
            state = .failed(error.localizedDescription)
            throw error
        }
    }

    /// First-time pairing: scan -> connect -> bindingDevice(.binNormal). On bind failure, disconnect.
    func scanAndBind() async throws {
        await start()
        state = .scanning
        do {
            let id: String = try await withCheckedThrowingContinuation { continuation in
                let once = OneShot()
                sdk.scan(timeOut: 15, devices: { [weak self] devices in
                    // VERIFY on Mac: pick the Noise watch by name/MAC instead of the first result.
                    guard let id = devices.first?.device?.id, !id.isEmpty, once.claim() else { return }
                    self?.sdk.stopScan()
                    continuation.resume(returning: id)
                }, endScan: {
                    guard once.claim() else { return }
                    continuation.resume(throwing: WatchBridgeError.noDeviceFound)
                })
            }
            state = .binding
            try await connect(id: id)
            do {
                try await bind()
            } catch {
                disconnect()
                throw error
            }
            state = .connected(deviceName: deviceName)
        } catch {
            state = .failed(error.localizedDescription)
            throw error
        }
    }

    /// iOS CreekSDK has no `setMessageApp`: the local notification is mirrored to the watch by ANCS.
    func pushNotification(_ snapshot: UsageSnapshot) async throws {
        try await NotificationHelper.postUsage(snapshot)
    }

    func pushDialImage(_ png: Data, name: String) async throws {
        guard !png.isEmpty else { throw WatchBridgeError.emptyDial }
        guard case .connected = state else { throw WatchBridgeError.notConnected }
        // VERIFY on Mac: `aiDialSendImages(images:type:dialName:)` is fire-and-forget (no callback)
        // and documented for AI-dial sessions; whether it installs a dial outside a session and
        // accepts a 466x466 PNG is unverified (bridge-app-spec §7). Fallback: parsePhotoDial ->
        // encodePhotoDial -> upload(fileName:fileData:).
        sdk.aiDialSendImages(images: [png], type: .normal, dialName: name)
    }

    func disconnect() {
        state = .disconnected
        sdk.disconnect(success: {}, failure: { [weak self] _, message in
            Task { @MainActor in self?.state = .failed("Disconnect failed: \(message)") }
        })
    }

    // MARK: - Private

    private func connect(id: String) async throws {
        let connected: Bool = await withCheckedContinuation { continuation in
            let once = OneShot()
            sdk.connect(id: id) { isConnected in
                guard once.claim() else { return }
                continuation.resume(returning: isConnected)
            }
        }
        guard connected else { throw WatchBridgeError.connectionRefused }
    }

    private func bind() async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            let once = OneShot()
            sdk.bindingDevice(bindType: .binNormal, id: nil, code: nil, success: {
                guard once.claim() else { return }
                continuation.resume()
            }, failure: {
                guard once.claim() else { return }
                continuation.resume(throwing: WatchBridgeError.bindFailed)
            })
        }
    }

    private func handleDeviceState(_ status: connectionStatus, name: String) {
        switch status {
        case .connect, .sync, .syncComplete:
            if !name.isEmpty { deviceName = name }
            state = .connected(deviceName: deviceName)
        case .none, .unconnected:
            if case .connected = state { state = .disconnected }
        default:
            break
        }
    }
}
#endif

@MainActor
enum WatchBridgeFactory {
    static func make() -> any WatchBridge {
        #if canImport(CreekSDK)
        return CreekWatchBridge()
        #else
        return PreviewWatchBridge()
        #endif
    }
}
