import Foundation
import UserNotifications

enum NotificationHelper {
    /// Asks for alert + sound permission and makes foreground notifications present
    /// (otherwise iOS drops them while the app is open and ANCS never sees them).
    static func requestAuthorization() async -> Bool {
        installForegroundPresenter()
        return (try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])) ?? false
    }

    /// Codex's original name, kept as an alias.
    static func requestPermission() async -> Bool {
        await requestAuthorization()
    }

    /// Posts the usage as a local notification. iOS has no `setMessageApp` in CreekSDK,
    /// so the watch receives this through ANCS (bridge-app-spec §2).
    static func postUsage(_ snapshot: UsageSnapshot) async throws {
        let content = UNMutableNotificationContent()
        content.title = "ClaudeWrist"
        content.body = snapshot.notificationBody
        content.sound = .default

        // Unique per post: re-notifying the same snapshot should still reach the watch.
        let request = UNNotificationRequest(
            identifier: "usage-\(snapshot.updatedAt.timeIntervalSince1970)-\(Date().timeIntervalSince1970)",
            content: content,
            trigger: nil
        )
        try await UNUserNotificationCenter.current().add(request)
    }

    static func installForegroundPresenter() {
        let center = UNUserNotificationCenter.current()
        if center.delegate == nil {
            center.delegate = ForegroundPresenter.shared
        }
    }
}

/// Retained singleton: `UNUserNotificationCenter.delegate` is weak.
private final class ForegroundPresenter: NSObject, UNUserNotificationCenterDelegate {
    static let shared = ForegroundPresenter()

    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .list, .sound])
    }
}
