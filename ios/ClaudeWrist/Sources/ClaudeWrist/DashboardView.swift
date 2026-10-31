import SwiftUI

/// Main screen: usage header, actions, watch status and dial preview.
struct DashboardView: View {
    @EnvironmentObject private var vm: DashboardViewModel

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 16) {
                    if let error = vm.lastError { errorBanner(error) }
                    UsageHeaderCard(snapshot: vm.snapshot)
                    actions
                    WatchStatusCard()
                    dialPreview
                    if let status = vm.lastStatus {
                        Text(status).font(.footnote).foregroundStyle(.secondary)
                    }
                }
                .padding()
            }
            .background(WristTheme.background.ignoresSafeArea())
            .refreshable { await vm.refresh() }
            .navigationTitle("ClaudeWrist")
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    NavigationLink { SettingsView() } label: {
                        Image(systemName: "gearshape")
                    }
                    .accessibilityLabel("Settings")
                }
            }
        }
    }

    private var actions: some View {
        LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 12) {
            actionButton("Refresh", icon: "arrow.clockwise", busy: vm.isRefreshing) {
                Task { await vm.refresh() }
            }
            actionButton("Notify watch", icon: "bell.badge", busy: false) {
                Task { await vm.notify() }
            }
            actionButton("Render dial", icon: "paintbrush", busy: false) {
                vm.renderDial()
            }
            actionButton("Push dial", icon: "arrow.up.circle", busy: vm.isBusy) {
                Task { await vm.pushDial() }
            }
        }
        .disabled(vm.isBusy)
    }

    private func actionButton(_ title: String, icon: String, busy: Bool,
                              action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 8) {
                if busy { ProgressView() } else { Image(systemName: icon) }
                Text(title).lineLimit(1).minimumScaleFactor(0.8)
            }
            .frame(maxWidth: .infinity, minHeight: 44)
        }
        .buttonStyle(.bordered)
    }

    @ViewBuilder
    private var dialPreview: some View {
        if let image = vm.dialPreview {
            VStack(alignment: .leading, spacing: 8) {
                Text("DIAL PREVIEW").font(.caption2.weight(.bold)).foregroundStyle(.secondary)
                Image(uiImage: image)
                    .resizable()
                    .interpolation(.high)
                    .aspectRatio(DialRenderer.size, contentMode: .fit)
                    .frame(maxWidth: 260)
                    .clipShape(RoundedRectangle(cornerRadius: 40, style: .continuous))
                    .frame(maxWidth: .infinity)
                    .accessibilityLabel("Rendered watch dial")
            }
            .cardStyle()
        }
    }

    private func errorBanner(_ message: String) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill")
            Text(message).font(.footnote).frame(maxWidth: .infinity, alignment: .leading)
            Button { vm.lastError = nil } label: { Image(systemName: "xmark") }
                .accessibilityLabel("Dismiss error")
        }
        .foregroundStyle(.white)
        .padding(12)
        .background(Color.red.opacity(0.75), in: RoundedRectangle(cornerRadius: 12))
    }
}

/// Big today-tokens number plus the secondary metrics.
struct UsageHeaderCard: View {
    let snapshot: UsageSnapshot

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("TODAY").font(.caption.weight(.bold)).tracking(2).foregroundStyle(.secondary)
                Spacer()
                if snapshot.activeNow { activePill }
            }
            Text(UsageSnapshot.format(tokens: snapshot.todayTokens))
                .font(.system(size: 56, weight: .bold, design: .rounded))
                .foregroundStyle(WristTheme.accent)
                .minimumScaleFactor(0.5)
                .lineLimit(1)
            Text("tokens today").font(.subheadline).foregroundStyle(.secondary)
            HStack(alignment: .top) {
                metric("SESSIONS", "\(snapshot.todaySessions)")
                metric("7 DAYS", UsageSnapshot.format(tokens: snapshot.sevenDayTokens))
                metric("OUTPUT", UsageSnapshot.format(tokens: snapshot.outputTokensToday))
            }
            Text("Generated \(snapshot.generated.formatted(date: .abbreviated, time: .shortened))")
                .font(.caption).foregroundStyle(.secondary)
        }
        .cardStyle()
    }

    private var activePill: some View {
        Label("Active now", systemImage: "circle.fill")
            .font(.caption.weight(.semibold))
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(Color.green.opacity(0.2), in: Capsule())
            .foregroundStyle(.green)
    }

    private func metric(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption2.weight(.bold)).foregroundStyle(.secondary)
            Text(value).font(.title3.weight(.semibold))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Connection state of the watch bridge with Connect / Disconnect.
struct WatchStatusCard: View {
    @EnvironmentObject private var vm: DashboardViewModel

    var body: some View {
        HStack(spacing: 12) {
            Circle().fill(dotColor).frame(width: 10, height: 10)
            VStack(alignment: .leading, spacing: 2) {
                Text("WATCH").font(.caption2.weight(.bold)).foregroundStyle(.secondary)
                Text(vm.watchState.label).font(.headline)
                Text(vm.bridgeKindLabel).font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if vm.isConnected {
                Button("Disconnect", role: .destructive) { vm.disconnect() }
                    .buttonStyle(.bordered)
            } else {
                Button("Connect") { Task { await vm.connect() } }
                    .buttonStyle(.borderedProminent)
                    .disabled(vm.isBusy)
            }
        }
        .cardStyle()
    }

    private var dotColor: Color {
        switch vm.watchState {
        case .connected: return .green
        case .failed: return .red
        case .initializing, .scanning, .binding: return .yellow
        case .idle, .disconnected: return .gray
        }
    }
}

extension View {
    /// Dark rounded card used by every dashboard section.
    func cardStyle() -> some View {
        padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(WristTheme.card, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
    }
}
