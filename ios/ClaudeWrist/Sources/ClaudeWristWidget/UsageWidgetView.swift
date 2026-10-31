import SwiftUI
import WidgetKit

enum WidgetPalette {
    static let background = Color(red: 0.08, green: 0.08, blue: 0.09)
    static let accent = Color(red: 0.85, green: 0.47, blue: 0.34)
    static let primaryText = Color.white
    static let secondaryText = Color.white.opacity(0.6)
    static let live = Color.green
}

struct UsageWidgetView: View {
    let entry: UsageEntry

    @Environment(\.widgetFamily) private var family

    private var snapshot: UsageSnapshot { entry.snapshot }

    var body: some View {
        switch family {
        case .systemMedium:
            mediumBody
        default:
            smallBody
        }
    }

    // MARK: Small

    private var smallBody: some View {
        VStack(alignment: .leading, spacing: 2) {
            header
            Spacer(minLength: 0)
            Text(UsageSnapshot.format(tokens: snapshot.todayTokens))
                .font(.system(size: 36, weight: .bold, design: .rounded))
                .monospacedDigit()
                .foregroundColor(WidgetPalette.primaryText)
                .lineLimit(1)
                .minimumScaleFactor(0.5)
            Text("today")
                .font(.caption.weight(.semibold))
                .foregroundColor(WidgetPalette.accent)
            Spacer(minLength: 0)
            Text(sessionsLabel(snapshot.todaySessions))
                .font(.caption2)
                .foregroundColor(WidgetPalette.secondaryText)
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }

    // MARK: Medium

    private var mediumBody: some View {
        VStack(alignment: .leading, spacing: 6) {
            header
            HStack(alignment: .top, spacing: 16) {
                VStack(alignment: .leading, spacing: 6) {
                    metric(value: UsageSnapshot.format(tokens: snapshot.todayTokens), caption: "today", large: true)
                    metric(value: "\(snapshot.todaySessions)", caption: snapshot.todaySessions == 1 ? "session" : "sessions", large: false)
                }
                .frame(maxWidth: .infinity, alignment: .leading)

                VStack(alignment: .leading, spacing: 6) {
                    metric(value: UsageSnapshot.format(tokens: snapshot.sevenDayTokens), caption: "7 days · \(sessionsLabel(snapshot.sevenDaySessions))", large: true)
                    metric(value: UsageSnapshot.format(tokens: snapshot.outputTokensToday), caption: "output today", large: false)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            Spacer(minLength: 0)
            Text("Updated \(snapshot.generated.formatted(date: .omitted, time: .shortened))")
                .font(.caption2)
                .foregroundColor(WidgetPalette.secondaryText)
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }

    // MARK: Pieces

    private var header: some View {
        HStack(spacing: 6) {
            Text("CLAUDE")
                .font(.caption2.weight(.heavy))
                .tracking(1)
                .foregroundColor(WidgetPalette.accent)
            Spacer(minLength: 0)
            if snapshot.activeNow {
                Circle()
                    .fill(WidgetPalette.live)
                    .frame(width: 8, height: 8)
                    .accessibilityLabel("Active now")
            }
        }
    }

    private func metric(value: String, caption: String, large: Bool) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(value)
                .font(.system(size: large ? 26 : 18, weight: .bold, design: .rounded))
                .monospacedDigit()
                .foregroundColor(WidgetPalette.primaryText)
                .lineLimit(1)
                .minimumScaleFactor(0.5)
            Text(caption)
                .font(.caption2)
                .foregroundColor(large ? WidgetPalette.accent : WidgetPalette.secondaryText)
                .lineLimit(1)
        }
    }

    private func sessionsLabel(_ count: Int) -> String {
        count == 1 ? "1 session" : "\(count) sessions"
    }
}

// MARK: - Previews

// `#Preview(as:timeline:)` for widgets is iOS 17+; the target is iOS 16, so use PreviewProvider.
#if DEBUG
struct UsageWidgetView_Previews: PreviewProvider {
    static var previews: some View {
        Group {
            UsageWidgetView(entry: UsageEntry(date: Date(), snapshot: .demo))
                .widgetBackground(WidgetPalette.background)
                .previewContext(WidgetPreviewContext(family: .systemSmall))
                .previewDisplayName("Small")
            UsageWidgetView(entry: UsageEntry(date: Date(), snapshot: .demo))
                .widgetBackground(WidgetPalette.background)
                .previewContext(WidgetPreviewContext(family: .systemMedium))
                .previewDisplayName("Medium")
        }
    }
}
#endif
