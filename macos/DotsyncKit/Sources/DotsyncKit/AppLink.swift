import Foundation

/// dotsync:// links the widget uses to open the app's window at a task, and
/// the one the auto-switch checker wakes the app with (no window).
public enum AppLink: Equatable, Sendable {
    /// 사용량, at a tool's accounts or the ones shown last.
    case open(AccountTool? = nil)
    /// Switch to the account, asking first (the login in use isn't saved).
    case use(String, AccountTool = .claude)
    case relogin(String, AccountTool = .claude)
    case autoSwitch(AutoSwitchRequest, AccountTool = .claude)

    public var url: URL {
        var components = URLComponents()
        components.scheme = "dotsync"
        switch self {
        case .open(let tool):
            components.host = "open"
            if let tool { components.queryItems = [URLQueryItem(name: "tool", value: tool.rawValue)] }
        case .use(let name, let tool):
            components.host = "use"
            components.queryItems = Self.account(name, tool)
        case .relogin(let name, let tool):
            components.host = "relogin"
            components.queryItems = Self.account(name, tool)
        case .autoSwitch(let request, let tool):
            components.host = "auto-switch"
            components.queryItems = [URLQueryItem(name: "why", value: request.rawValue)] + Self.item(tool)
        }
        return components.url!
    }

    /// The tool whose accounts the link is about; nil leaves the choice as it is.
    public var tool: AccountTool? {
        switch self {
        case .open(let tool): tool
        case .use(_, let tool), .relogin(_, let tool), .autoSwitch(_, let tool): tool
        }
    }

    /// Claude's links name no tool: they are older than the other one.
    private static func account(_ name: String, _ tool: AccountTool) -> [URLQueryItem] {
        [URLQueryItem(name: "name", value: name)] + item(tool)
    }

    private static func item(_ tool: AccountTool) -> [URLQueryItem] {
        tool == .claude ? [] : [URLQueryItem(name: "tool", value: tool.rawValue)]
    }

    public init?(url: URL) {
        guard url.scheme == "dotsync",
              let components = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return nil }
        let name = components.queryItems?.first { $0.name == "name" }?.value
        let why = components.queryItems?.first { $0.name == "why" }?.value.flatMap(AutoSwitchRequest.init(rawValue:))
        let tool = components.queryItems?.first { $0.name == "tool" }?.value.flatMap(AccountTool.init(rawValue:))
        switch (components.host, name, why) {
        case ("open", _, _): self = .open(tool)
        case ("use", let name?, _): self = .use(name, tool ?? .claude)
        case ("relogin", let name?, _): self = .relogin(name, tool ?? .claude)
        case ("auto-switch", _, let why?): self = .autoSwitch(why, tool ?? .claude)
        default: return nil
        }
    }
}
