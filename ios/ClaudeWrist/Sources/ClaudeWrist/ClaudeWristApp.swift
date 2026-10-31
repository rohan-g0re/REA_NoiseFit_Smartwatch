import SwiftUI

/// Entry point. Owns the single `DashboardViewModel` and hands it to every screen
/// through the environment so the dashboard and settings share one bridge.
@main
struct ClaudeWristApp: App {
    @StateObject private var vm = DashboardViewModel()

    var body: some Scene {
        WindowGroup {
            DashboardView()
                .environmentObject(vm)
                .preferredColorScheme(.dark)
                .tint(WristTheme.accent)
                .task { await vm.bootstrap() }
        }
    }
}

/// Shared palette for the app target.
enum WristTheme {
    static let accent = Color(red: 0.85, green: 0.47, blue: 0.34)
    static let card = Color(white: 0.11)
    static let background = Color(white: 0.05)
}
