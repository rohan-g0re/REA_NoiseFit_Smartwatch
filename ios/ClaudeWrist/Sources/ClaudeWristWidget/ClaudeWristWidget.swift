import SwiftUI
import WidgetKit

// MARK: - Timeline

struct UsageEntry: TimelineEntry {
    let date: Date
    let snapshot: UsageSnapshot
}

struct UsageProvider: TimelineProvider {
    func placeholder(in context: Context) -> UsageEntry {
        UsageEntry(date: Date(), snapshot: .demo)
    }

    func getSnapshot(in context: Context, completion: @escaping (UsageEntry) -> Void) {
        completion(UsageEntry(date: Date(), snapshot: UsageStore.load() ?? .demo))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<UsageEntry>) -> Void) {
        let now = Date()
        let entry = UsageEntry(date: now, snapshot: UsageStore.load() ?? .demo)
        let refresh = Date().addingTimeInterval(30 * 60)
        completion(Timeline(entries: [entry], policy: .after(refresh)))
    }
}

// MARK: - Widget

struct ClaudeWristWidget: Widget {
    let kind: String = UsageStore.widgetKind

    var body: some WidgetConfiguration {
        StaticConfiguration(kind: kind, provider: UsageProvider()) { entry in
            UsageWidgetView(entry: entry)
                .widgetBackground(WidgetPalette.background)
        }
        .configurationDisplayName("Claude usage")
        .description("Today's Claude token usage.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

// MARK: - Background compatibility

/// iOS 17 requires widgets to declare their background with `containerBackground(for: .widget)`
/// and applies system content margins itself. iOS 16 has neither, so pad and fill manually.
private struct WidgetBackgroundModifier: ViewModifier {
    let color: Color

    func body(content: Content) -> some View {
        if #available(iOS 17.0, *) {
            content
                .containerBackground(for: .widget) {
                    color
                }
        } else {
            content
                .padding()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(color)
        }
    }
}

extension View {
    func widgetBackground(_ color: Color) -> some View {
        modifier(WidgetBackgroundModifier(color: color))
    }
}
