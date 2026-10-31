import Combine
import SwiftUI
import UIKit

/// Drives the dashboard: usage fetch, widget refresh, notification mirror,
/// dial rendering and the watch bridge connection.
@MainActor
final class DashboardViewModel: ObservableObject {
    static let usageURLKey = "usageURL"

    @Published var snapshot: UsageSnapshot
    @Published var isRefreshing = false
    @Published var isBusy = false
    @Published var lastError: String?
    @Published var lastStatus: String?
    @Published var watchState: WatchConnectionState
    @Published var dialPreview: UIImage?
    @Published private(set) var usageURLString: String {
        didSet { UserDefaults.standard.set(usageURLString, forKey: Self.usageURLKey) }
    }

    let bridge: WatchBridge
    private var didBootstrap = false

    init(snapshot: UsageSnapshot? = nil, bridge: WatchBridge? = nil) {
        let resolvedBridge = bridge ?? WatchBridgeFactory.make()
        self.bridge = resolvedBridge
        self.snapshot = snapshot ?? UsageStore.load() ?? .demo
        self.watchState = resolvedBridge.state
        self.usageURLString = UserDefaults.standard.string(forKey: Self.usageURLKey)
            ?? UsageFetcher.defaultURL.absoluteString
        resolvedBridge.statePublisher
            .receive(on: DispatchQueue.main)
            .assign(to: &$watchState)
    }

    // MARK: - Derived

    var usageURL: URL? { Self.validatedURL(usageURLString) }

    var isConnected: Bool {
        if case .connected = watchState { return true }
        return false
    }

    /// "Creek SDK" when the real bridge is active, "Preview" for the stub.
    var bridgeKindLabel: String {
        String(describing: type(of: bridge)).contains("Creek") ? "Creek SDK" : "Preview"
    }

    // MARK: - Lifecycle

    func bootstrap() async {
        guard !didBootstrap else { return }
        didBootstrap = true
        renderDial()
        await bridge.start()
        await refresh()
    }

    // MARK: - Usage

    func refresh() async {
        guard !isRefreshing else { return }
        guard let url = usageURL else {
            lastError = "Usage URL is invalid. Fix it in Settings."
            return
        }
        isRefreshing = true
        defer { isRefreshing = false }
        do {
            let fresh = try await UsageFetcher(url: url).fetch()
            snapshot = fresh
            try UsageStore.save(fresh)
            UsageStore.reloadWidgets()
            if dialPreview != nil { renderDial() }
            lastError = nil
            lastStatus = "Updated \(fresh.generated.formatted(date: .omitted, time: .shortened))"
        } catch {
            lastError = "Refresh failed: \(error.localizedDescription)"
        }
    }

    // MARK: - Watch actions

    func notify() async {
        await runWatchTask("Notification") {
            let granted = await NotificationHelper.requestAuthorization()
            guard granted else {
                throw DashboardError.notificationsDenied
            }
            try await self.bridge.pushNotification(self.snapshot)
            return "Notification sent"
        }
    }

    func renderDial() {
        let png = DialRenderer.renderPNG(snapshot: snapshot)
        dialPreview = UIImage(data: png)
        if dialPreview == nil { lastError = "Dial render produced no image." }
    }

    func pushDial() async {
        await runWatchTask("Dial push") {
            let png = DialRenderer.renderPNG(snapshot: self.snapshot)
            self.dialPreview = UIImage(data: png)
            try await self.bridge.pushDialImage(png, name: "claude")
            return "Dial pushed (\(png.count / 1024) KB)"
        }
    }

    func connect() async {
        await runWatchTask("Connect") {
            await self.bridge.start()
            do {
                try await self.bridge.connectBound()
            } catch {
                try await self.bridge.scanAndBind()
            }
            return self.bridge.state.label
        }
    }

    func disconnect() {
        bridge.disconnect()
        lastStatus = "Disconnected"
    }

    // MARK: - Settings

    /// Saves the URL if valid. Returns false (and keeps the old value) otherwise.
    @discardableResult
    func setUsageURL(_ string: String) -> Bool {
        let trimmed = string.trimmingCharacters(in: .whitespacesAndNewlines)
        guard Self.validatedURL(trimmed) != nil else { return false }
        usageURLString = trimmed
        return true
    }

    func resetUsageURL() {
        usageURLString = UsageFetcher.defaultURL.absoluteString
    }

    static func validatedURL(_ string: String) -> URL? {
        guard let url = URL(string: string.trimmingCharacters(in: .whitespacesAndNewlines)),
              let scheme = url.scheme?.lowercased(), scheme == "https" || scheme == "http",
              let host = url.host, !host.isEmpty else { return nil }
        return url
    }

    // MARK: - Helpers

    private func runWatchTask(_ name: String, _ work: () async throws -> String) async {
        guard !isBusy else { return }
        isBusy = true
        defer { isBusy = false }
        do {
            lastStatus = try await work()
            lastError = nil
        } catch {
            lastError = "\(name) failed: \(error.localizedDescription)"
        }
    }
}

enum DashboardError: LocalizedError {
    case notificationsDenied

    var errorDescription: String? {
        switch self {
        case .notificationsDenied:
            return "Notifications are off for ClaudeWrist. Enable them in iOS Settings."
        }
    }
}
