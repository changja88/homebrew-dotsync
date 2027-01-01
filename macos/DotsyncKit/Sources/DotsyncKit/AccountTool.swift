import Foundation

/// The tool whose accounts 사용량 shows and switches. Each has its own dotsync
/// command, files beside the other's in the app group, and words on screen.
public enum AccountTool: String, CaseIterable, Sendable {
    case claude
    /// Codex, whose logins are ChatGPT accounts.
    case codex

    /// The dotsync command group.
    var command: String {
        switch self {
        case .claude: "account"
        case .codex: "codex-account"
        }
    }

    /// Before a file's name. Claude's files came first and keep theirs, which
    /// the widgets and the auto-switch checker read.
    var filePrefix: String {
        switch self {
        case .claude: ""
        case .codex: "codex-"
        }
    }

    /// Only Claude's login says when it must be renewed in the browser.
    public var showsLoginExpiry: Bool { self == .claude }

    /// dotsync can keep the login in use without the browser: Codex's is a
    /// file, Claude's belongs to the folder it logged in from.
    public var savesLoginInUse: Bool { self == .codex }
}

/// What 사용량 and the widgets say about the tool's accounts.
public enum AccountText {
    /// Whose accounts they are, as the tabs and the widgets name them.
    public static func accountsName(_ tool: AccountTool) -> String {
        switch tool {
        case .claude: "Claude"
        case .codex: "GPT"
        }
    }

    /// The tool that uses the login.
    public static func toolName(_ tool: AccountTool) -> String {
        switch tool {
        case .claude: "Claude"
        case .codex: "Codex"
        }
    }

    /// The steps in "계정 추가" and "다시 로그인".
    public static func loginSteps(_ tool: AccountTool, adding: Bool) -> String {
        let account = adding ? "추가할" : "이"
        switch tool {
        case .claude:
            return """
            1. 크롬에서 claude.ai가 \(account) 계정으로 로그인돼 있는지 확인
            2. "브라우저에서 로그인"을 누르고, 열린 크롬 화면에서 승인
            3. 끝나면 저장된 이메일이 여기에 표시돼요
            """
        case .codex:
            return """
            1. 브라우저에서 chatgpt.com이 \(account) 계정으로 로그인돼 있는지 확인
            2. "브라우저에서 로그인"을 누르고, 열린 화면에서 계정을 확인한 뒤 완료 화면이 나올 때까지 진행
            3. 끝나면 저장된 이메일이 여기에 표시돼요
            """
        }
    }

    public static func failure(_ error: CLIError, tool: AccountTool) -> String {
        switch error.code {
        case "busy": "다른 작업 중이에요 — 잠시 후 다시 해 주세요"
        case "claude_missing": "Claude Code가 설치돼 있지 않아요"
        case "codex_missing": "Codex가 설치돼 있지 않아요"
        case "login_required": "로그인이 풀렸어요 — 다시 로그인해 주세요"
        case "wrong_account":
            switch tool {
            case .claude: "브라우저에서 승인한 계정이 달라요 — 크롬을 그 계정으로 바꾸고 다시 해 주세요"
            case .codex: "브라우저에서 승인한 계정이 달라요 — chatgpt.com을 그 계정으로 바꾸고 다시 해 주세요"
            }
        case "already_saved": "이미 저장된 계정이에요 — 브라우저에서 다른 계정으로 로그인한 뒤 다시 해 주세요"
        case "name_taken": "같은 이름의 계정이 있어요 — 다른 이름을 써 주세요"
        case "codex_busy": "Codex가 답변하는 중이에요 — 지금 바꾸면 답변이 끊겨요. 끝난 뒤에 다시 해 주세요"
        case "codex_unreachable": "켜져 있는 Codex의 상태를 확인하지 못해 바꾸지 않았어요 — 잠시 후 다시 해 주세요"
        case "unsupported_store": "Codex가 로그인을 파일이 아닌 곳에 저장하도록 설정돼 있어 바꿀 수 없어요"
        case "cancelled": "취소했어요"
        case "not_found": "이 계정이 이 맥에 없어요 — 새로고침해 주세요"
        default: error.message
        }
    }

    /// After a switch that something open may not have followed; nil when all did.
    public static func stillOnOld(_ places: [String]) -> String? {
        var notes: [String] = []
        if places.contains("daemon") {
            notes.append("켜져 있는 Codex가 따라왔는지 확인하지 못했어요. 작업이 없을 때 터미널에서 codex app-server daemon restart를 실행해 주세요.")
        }
        if places.contains("chatgpt") {
            notes.append("ChatGPT 앱은 껐다 켜야 바뀐 계정을 써요.")
        }
        return notes.isEmpty ? nil : "계정을 바꿨어요 — " + notes.joined(separator: " ")
    }
}
