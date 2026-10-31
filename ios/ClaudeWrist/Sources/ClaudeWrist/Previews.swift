import SwiftUI

#if DEBUG
#Preview("Dashboard") {
    DashboardView()
        .environmentObject(DashboardViewModel(snapshot: .demo))
        .preferredColorScheme(.dark)
        .tint(WristTheme.accent)
}

#Preview("Settings") {
    NavigationStack { SettingsView() }
        .environmentObject(DashboardViewModel(snapshot: .demo))
        .preferredColorScheme(.dark)
        .tint(WristTheme.accent)
}

#Preview("Usage header") {
    UsageHeaderCard(snapshot: .demo)
        .padding()
        .background(WristTheme.background)
        .preferredColorScheme(.dark)
}

#Preview("Watch status") {
    WatchStatusCard()
        .padding()
        .environmentObject(DashboardViewModel(snapshot: .demo))
        .preferredColorScheme(.dark)
}
#endif
