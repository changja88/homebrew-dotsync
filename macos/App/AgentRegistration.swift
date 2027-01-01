import DotsyncKit
import Foundation
import ServiceManagement

/// Puts the auto-switch LaunchAgent into launchd and takes it out again
/// (`AutoSwitchAgent` decides its content). Both tools share the one agent: it
/// is in while either's auto switch is on. `launchctl` runs as the person,
/// in their GUI domain: no password. It blocks while launchctl works, so
/// callers run it off the main actor.
enum AgentRegistration {
    private static var plistURL: URL {
        AutoSwitchAgent.plistURL(home: FileManager.default.homeDirectoryForCurrentUser)
    }

    private static var service: String { "gui/\(getuid())/\(AutoSwitchAgent.label)" }

    /// The plist for this copy of the app and the tools switched on now; nil
    /// without the app group folder.
    static func wanted() -> AgentPlist? {
        guard let executable = Bundle.main.executableURL,
              let folder = UsageStore.shared()?.fileURL.deletingLastPathComponent() else { return nil }
        return AgentPlist(executable: executable, watched: folder,
                          interval: isOn(.codex) ? AutoSwitchRules.codexCheckInterval : nil)
    }

    private static func isOn(_ tool: AccountTool) -> Bool {
        AutoSwitchStore.shared(tool)?.loadSettings().enabled ?? false
    }

    private static func remove() {
        _ = launchctl(["bootout", service])
        try? FileManager.default.removeItem(at: plistURL)
    }

    /// A loaded agent reads `.enabled` (spike 1d); one turned off in System
    /// Settings asks for approval. launchctl runs here only in the seconds
    /// before login items record a new agent; `print` returns at once.
    static func state(enabled: Bool) -> AgentState {
        guard enabled else { return .off }
        guard FileManager.default.fileExists(atPath: plistURL.path) else { return .notInstalled }
        let background: BackgroundItemStatus = switch SMAppService.statusForLegacyPlist(at: plistURL) {
        case .enabled: .enabled
        case .requiresApproval: .requiresApproval
        default: .noRecord
        }
        return AutoSwitchAgent.state(background: background, isLoaded: { launchctl(["print", service]).status == 0 })
    }

    /// The agent matches both tools' settings and this copy of the app: after
    /// a tool was turned on or off, and at launch (the app was moved, or a
    /// Homebrew upgrade took the agent out until the app is opened). Throws
    /// `AutoSwitchAgent.InstallFailure` with launchctl's words.
    static func reconcile() throws {
        guard let wanted = wanted() else { return }
        let installed = (try? Data(contentsOf: plistURL)).flatMap(AgentPlist.init(data:))
        switch AutoSwitchAgent.action(enabled: AccountTool.allCases.contains(where: isOn), installed: installed,
                                      wanted: wanted) {
        case .none: break
        case .install: try AutoSwitchAgent.install(wanted, at: plistURL, uid: getuid(), launchctl: launchctl)
        case .remove: remove()
        }
    }

    private static func launchctl(_ arguments: [String]) -> (status: Int32, error: String) {
        let process = Process()
        let errors = Pipe()
        process.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        process.arguments = arguments
        process.standardOutput = FileHandle.nullDevice
        process.standardError = errors
        do {
            try process.run()
        } catch {
            return (-1, error.localizedDescription)
        }
        process.waitUntilExit()
        let text = String(decoding: errors.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        return (process.terminationStatus, text.trimmingCharacters(in: .whitespacesAndNewlines))
    }
}
