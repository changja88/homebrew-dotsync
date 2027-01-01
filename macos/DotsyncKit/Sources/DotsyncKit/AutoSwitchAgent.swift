import Foundation

/// The LaunchAgent behind auto switch: launchd runs the app's own executable
/// in check mode whenever the app group folder changes (claude-hud writes
/// live-usage.json there after each answer), and every five minutes too while
/// Codex's accounts are switched. One agent for both tools: macOS asks the
/// person to allow each one. The app writes the plist with
/// real paths when auto switch is turned on — launchd expands no `~`, so a
/// fixed plist inside the app (SMAppService.agent) can't name the folder.
public enum AutoSwitchAgent {
    public static let label = "com.changja88.dotsync.autoswitch"
    /// The first argument that makes the app's executable check and exit.
    public static let checkArgument = "--auto-switch-check"
    /// Names the agent "dotsync" in System Settings' login items.
    public static let appBundleID = "com.changja88.dotsync"

    public static func plistURL(home: URL) -> URL {
        home.appendingPathComponent("Library/LaunchAgents/\(label).plist")
    }

    /// What reconciling the installed agent with the setting takes. A
    /// translocated app runs from a random copy gone at its next launch, so
    /// its path is never written.
    public static func action(enabled: Bool, installed: AgentPlist?, wanted: AgentPlist) -> AgentAction {
        guard enabled else { return installed == nil ? .none : .remove }
        guard !wanted.executable.contains("/AppTranslocation/") else { return .none }
        return installed == wanted ? .none : .install
    }

    /// The agent's state once it is on and its plist is in place. Login items
    /// record an agent launchd just loaded only seconds later (2026-10-28:
    /// "record not found" right after bootstrap, found 8 s on), so without a
    /// record launchd itself says whether the check is in.
    public static func state(background: BackgroundItemStatus, isLoaded: () -> Bool) -> AgentState {
        switch background {
        case .enabled: .on
        case .requiresApproval: .needsApproval
        case .noRecord: isLoaded() ? .on : .notInstalled
        }
    }

    /// launchctl run with these arguments: its exit status and what it wrote
    /// to stderr.
    public typealias Launchctl = ([String]) -> (status: Int32, error: String)

    /// launchctl refused the agent; `message` is what it said.
    public struct InstallFailure: Error, Equatable {
        public var message: String
    }

    /// Writes the plist and loads it afresh in the person's GUI domain.
    /// bootout finishes on its own time and bootstrapping a label still
    /// loaded fails, so it waits until launchd lets go, 3 s at most. A failed
    /// bootstrap takes the plist away again: nothing is left half on.
    public static func install(_ plist: AgentPlist, at url: URL, uid: uid_t, launchctl: Launchctl,
                               pause: () -> Void = { Thread.sleep(forTimeInterval: 0.1) }) throws {
        let service = "gui/\(uid)/\(label)"
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try plist.data().write(to: url, options: .atomic)
        _ = launchctl(["bootout", service])
        for _ in 0..<30 {
            guard launchctl(["print", service]).status == 0 else { break }
            pause()
        }
        let result = launchctl(["bootstrap", "gui/\(uid)", url.path])
        guard result.status == 0 else {
            try? FileManager.default.removeItem(at: url)
            throw InstallFailure(message: result.error)
        }
    }
}

/// The plist's own content: which executable runs, which folder it watches,
/// and how often it runs besides.
public struct AgentPlist: Equatable, Sendable {
    public var executable: String
    public var watched: String
    /// Seconds; nil to run only when the folder changes.
    public var interval: Int?

    public init(executable: URL, watched: URL, interval: Int? = nil) {
        self.executable = executable.path
        self.watched = watched.path
        self.interval = interval
    }

    /// nil for a file that isn't this agent's plist.
    public init?(data: Data) {
        guard let plist = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any],
              let arguments = plist["ProgramArguments"] as? [String], let executable = arguments.first,
              let watched = (plist["WatchPaths"] as? [String])?.first
        else { return nil }
        self.executable = executable
        self.watched = watched
        interval = plist["StartInterval"] as? Int
    }

    /// No RunAtLoad or KeepAlive: the check runs only when the folder changes
    /// or the interval is up, at most every 10 s (launchd's default
    /// ThrottleInterval).
    public func data() throws -> Data {
        var plist: [String: Any] = [
            "Label": AutoSwitchAgent.label,
            "ProgramArguments": [executable, AutoSwitchAgent.checkArgument],
            "WatchPaths": [watched],
            "AssociatedBundleIdentifiers": [AutoSwitchAgent.appBundleID],
        ]
        if let interval { plist["StartInterval"] = interval }
        return try PropertyListSerialization.data(fromPropertyList: plist, format: .xml, options: 0)
    }
}

/// What System Settings' login items say about the agent's plist.
public enum BackgroundItemStatus: Equatable, Sendable {
    case enabled
    /// Turned off in System Settings → Login Items & Extensions.
    case requiresApproval
    case noRecord
}

public enum AgentAction: Equatable, Sendable {
    case none
    case install
    case remove
}

/// What the 자동 교체 menu says about the agent.
public enum AgentState: Equatable, Sendable {
    case off
    case on
    /// Turned off in System Settings → Login Items & Extensions.
    case needsApproval
    /// On, but launchd doesn't have it: the plist is missing or not loaded.
    case notInstalled
}
