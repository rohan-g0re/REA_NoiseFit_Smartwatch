import Foundation
import WidgetKit

/// One usage reading, as published by scripts/publish_usage.py and cached in the App Group.
/// Stored fields follow the app/widget contract; Codex's original display fields
/// (`dayLabel`, `tokens`, `sessions`, `change`, `updatedAt`) are kept as derived values.
struct UsageSnapshot: Codable, Equatable {
    let generated: Date
    let todayTokens: Int
    let todaySessions: Int
    let sevenDayTokens: Int
    let sevenDaySessions: Int
    let outputTokensToday: Int
    let activeNow: Bool
    let textLines: [String]
    let textShort: String

    // MARK: Codex display fields (derived; used by DialRenderer and NotificationHelper)

    var dayLabel: String { "TODAY" }
    var tokens: String { Self.format(tokens: todayTokens) }
    var sessions: Int { todaySessions }
    var updatedAt: Date { generated }

    /// Today against the 7-day daily average, e.g. "+12% vs 7d".
    var change: String {
        let average = Double(sevenDayTokens) / 7
        guard average > 0 else { return "NEW" }
        let delta = (Double(todayTokens) / average - 1) * 100
        return String(format: "%+.0f%% vs 7d", delta)
    }

    var updatedAtLabel: String {
        updatedAt.formatted(date: .omitted, time: .shortened)
    }

    // MARK: Contract helpers

    /// "48.2M today · 7 sessions"
    var compactSummary: String {
        "\(tokens) today · \(todaySessions) \(todaySessions == 1 ? "session" : "sessions")"
    }

    /// Body of the local notification that ANCS mirrors to the watch (keep it short).
    var notificationBody: String {
        "Claude: \(tokens) used · \(sessions) sessions"
    }

    /// 950 -> "950", 48_200_000 -> "48.2M", 2_000_000_000 -> "2B".
    static func format(tokens: Int) -> String {
        let value = Double(abs(tokens))
        let sign = tokens < 0 ? "-" : ""
        let units: [(scale: Double, suffix: String)] = [(1e9, "B"), (1e6, "M"), (1e3, "K")]
        for unit in units where value >= unit.scale {
            let scaled = value / unit.scale
            var text = scaled >= 100 ? String(format: "%.0f", scaled) : String(format: "%.1f", scaled)
            if text.hasSuffix(".0") { text.removeLast(2) }
            return sign + text + unit.suffix
        }
        return "\(tokens)"
    }

    static let demo = UsageSnapshot(
        generated: Date(),
        todayTokens: 48_200_000,
        todaySessions: 7,
        sevenDayTokens: 301_000_000,
        sevenDaySessions: 41,
        outputTokensToday: 1_300_000,
        activeNow: true,
        textLines: ["Today 48.2M tok / 7 sess", "7d 301M tok / 41 sess", "Active: yes"],
        textShort: "48.2M/7s 7d 301M *"
    )
}

// MARK: - Fetch

/// Downloads and decodes the usage JSON (gist raw URL or Vercel).
struct UsageFetcher {
    static let defaultURL = URL(string: "https://gist.githubusercontent.com/rohan-g0re/REDACTED_GIST_ID/raw/usage.json")!

    let url: URL

    init(url: URL = UsageFetcher.defaultURL) {
        self.url = url
    }

    func fetch() async throws -> UsageSnapshot {
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20)
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let (data, response) = try await URLSession.shared.data(for: request)
        if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
            throw UsageFetchError.http(http.statusCode)
        }
        return try Self.decode(data)
    }

    /// JSON keys: generated (ISO-8601), today{input,output,cache_create,cache_read,total,sessions},
    /// last_7d{same}, active_now, text_short, text_lines.
    static func decode(_ data: Data) throws -> UsageSnapshot {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { decoder in
            let container = try decoder.singleValueContainer()
            let string = try container.decode(String.self)
            if let date = UsageFetcher.parseDate(string) { return date }
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Unrecognised date: \(string)")
        }
        let payload = try decoder.decode(Payload.self, from: data)
        return UsageSnapshot(
            generated: payload.generated ?? Date(),
            todayTokens: payload.today.resolvedTotal,
            todaySessions: payload.today.sessions ?? 0,
            sevenDayTokens: payload.last7d.resolvedTotal,
            sevenDaySessions: payload.last7d.sessions ?? 0,
            outputTokensToday: payload.today.output ?? 0,
            activeNow: payload.activeNow ?? false,
            textLines: payload.textLines ?? [],
            textShort: payload.textShort ?? ""
        )
    }

    /// Accepts Python's `isoformat()` ("2026-10-31T12:00:00-04:00"), fractional seconds,
    /// and the `%z` fallback in publish_usage.py ("2026-10-31T12:00:00-0400").
    static func parseDate(_ string: String) -> Date? {
        let iso = ISO8601DateFormatter()
        if let date = iso.date(from: string) { return date }
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = iso.date(from: string) { return date }
        let fallback = DateFormatter()
        fallback.locale = Locale(identifier: "en_US_POSIX")
        fallback.dateFormat = "yyyy-MM-dd'T'HH:mm:ssZ"
        return fallback.date(from: string)
    }

    private struct Payload: Decodable {
        struct Bucket: Decodable {
            let input: Int?
            let output: Int?
            let cacheCreate: Int?
            let cacheRead: Int?
            let total: Int?
            let sessions: Int?

            enum CodingKeys: String, CodingKey {
                case input, output, total, sessions
                case cacheCreate = "cache_create"
                case cacheRead = "cache_read"
            }

            var resolvedTotal: Int {
                total ?? ((input ?? 0) + (output ?? 0) + (cacheCreate ?? 0) + (cacheRead ?? 0))
            }
        }

        let generated: Date?
        let today: Bucket
        let last7d: Bucket
        let activeNow: Bool?
        let textShort: String?
        let textLines: [String]?

        enum CodingKeys: String, CodingKey {
            case generated, today
            case last7d = "last_7d"
            case activeNow = "active_now"
            case textShort = "text_short"
            case textLines = "text_lines"
        }
    }
}

enum UsageFetchError: LocalizedError {
    case http(Int)

    var errorDescription: String? {
        switch self {
        case .http(let code): return "The usage URL returned HTTP \(code)."
        }
    }
}

// MARK: - App Group cache

/// Latest snapshot shared between the app and the widget through the App Group.
enum UsageStore {
    static let appGroup = "group.com.example.claudewrist"
    static let widgetKind = "ClaudeWristWidget"
    private static let snapshotKey = "latest-usage"

    static func save(_ snapshot: UsageSnapshot) throws {
        guard let defaults = UserDefaults(suiteName: appGroup) else {
            throw UsageStoreError.appGroupUnavailable
        }
        defaults.set(try JSONEncoder().encode(snapshot), forKey: snapshotKey)
    }

    /// nil when nothing is cached yet (or the cached data predates the current schema).
    static func load() -> UsageSnapshot? {
        guard let data = UserDefaults(suiteName: appGroup)?.data(forKey: snapshotKey) else { return nil }
        return try? JSONDecoder().decode(UsageSnapshot.self, from: data)
    }

    static func reloadWidgets() {
        WidgetCenter.shared.reloadTimelines(ofKind: widgetKind)
    }
}

enum UsageStoreError: LocalizedError {
    case appGroupUnavailable

    var errorDescription: String? {
        "App Group \(UsageStore.appGroup) is unavailable. Check the target entitlements."
    }
}
