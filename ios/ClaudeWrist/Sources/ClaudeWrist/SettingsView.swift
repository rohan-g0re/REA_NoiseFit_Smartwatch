import SwiftUI

/// Usage URL, about text and build info.
struct SettingsView: View {
    @EnvironmentObject private var vm: DashboardViewModel
    @State private var draftURL = ""
    @State private var saved = false

    private var draftIsValid: Bool { DashboardViewModel.validatedURL(draftURL) != nil }

    var body: some View {
        Form {
            Section {
                TextField("https://example.com/usage.json", text: $draftURL)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .onSubmit(save)
                    .onChange(of: draftURL) { _ in saved = false }
                if !draftURL.isEmpty && !draftIsValid {
                    Label("Enter a full http(s) URL", systemImage: "exclamationmark.circle")
                        .font(.footnote)
                        .foregroundStyle(.red)
                } else if saved {
                    Label("Saved", systemImage: "checkmark.circle")
                        .font(.footnote)
                        .foregroundStyle(.green)
                }
                Button("Save", action: save)
                    .disabled(!draftIsValid || draftURL == vm.usageURLString)
                Button("Reset to default") {
                    vm.resetUsageURL()
                    draftURL = vm.usageURLString
                    saved = true
                }
            } header: {
                Text("Usage URL")
            } footer: {
                Text("Raw JSON published by scripts/publish_usage.py (gist or Vercel). Default: \(UsageFetcher.defaultURL.absoluteString)")
            }

            Section("About") {
                Text("ClaudeWrist shows Claude usage on a Noise ColorFit Pro 6 Max: a local notification mirrored over ANCS, plus a 466x466 dial pushed through Creek's official SDK. Scope and safety boundaries are documented in docs/PROJECT-BRIEF.md.")
                    .font(.footnote)
            }

            Section("Build") {
                row("Watch bridge", vm.bridgeKindLabel)
                row("Bridge type", String(describing: type(of: vm.bridge)))
                row("Version", Self.versionString)
                row("Dial size", "\(Int(DialRenderer.size.width))x\(Int(DialRenderer.size.height))")
            }
        }
        .scrollContentBackground(.hidden)
        .background(WristTheme.background.ignoresSafeArea())
        .navigationTitle("Settings")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear { draftURL = vm.usageURLString }
    }

    private func save() {
        saved = vm.setUsageURL(draftURL)
        if saved { draftURL = vm.usageURLString }
    }

    private func row(_ title: String, _ value: String) -> some View {
        HStack {
            Text(title)
            Spacer()
            Text(value)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.trailing)
        }
    }

    private static var versionString: String {
        let info = Bundle.main.infoDictionary
        let version = info?["CFBundleShortVersionString"] as? String ?? "?"
        let build = info?["CFBundleVersion"] as? String ?? "?"
        return "\(version) (\(build))"
    }
}
