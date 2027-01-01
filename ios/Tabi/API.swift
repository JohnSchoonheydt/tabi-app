import CoreLocation
import Foundation

/// One event from the server's job stream (see server/server.py). Fields depend on `type`.
struct ServerEvent: Decodable {
    let type: String
    var t: String?
    var s: String?
    var q: String?
    var m: String?
    var name: String?
    var maps: String?
    var img: String?
    var lat: Double?
    var lon: Double?
    var model: String?
    var first: Double?
    var answer: Double?
    var total: Double?
    var tok_out: Int?
    var tok_in: Int?
    var tps: Double?
    var load: Double?
    var searches: Int?
    var blocks: [TextBlock]?
    var busy: String?       // with a status: other work is ahead of this answer ("video" or "other")
    var id: String?         // of a clip that is being made
}

/// How far a clip is: "waiting", "making", "done", or "failed" with the reason.
struct VideoState: Decodable {
    let state: String
    var reason: String?
}

struct JobPage: Decodable {
    let events: [ServerEvent]
    let next: Int
    let done: Bool
}

/// A chat as the server saves it under a name (see Sync.swift). The list carries no messages;
/// `deleted` marks a chat that was removed on some device.
struct SavedChat: Codable {
    var id: String
    var title: String
    var updated: Int
    var model: String?
    var deleted: Bool?
    var messages: [SavedMessage]?
}

struct SavedMessage: Codable {
    var id: String
    var role: String
    var content: String
    var places: [Place]?
    var overlay: [TextBlock]?
    var stats: SavedStats?
    var error: String?
    var video: Bool?        // it has a clip, which stays on the device that asked for it
    var photo: Bool?        // it came with a photo; the photo itself stays on the device that sent it
}

struct SavedStats: Codable {
    var model: String?
    var first: Double?
    var answer: Double?
    var total: Double?
    var tok_out: Int?
    var tok_in: Int?
    var tps: Double?
    var load: Double?
    var searches: Int?
}

enum APIError: Error {
    case unauthorized, gone, wrongPassword(String), http(Int)
}

/// Talks to the chat server. The login cookie lives in the shared cookie store, which iOS keeps across launches.
final class API {
    static let shared = API()

    let base: URL
    let session: URLSession

    private init() {
        // The server comes from the build (TABI_SERVER, see Tabi.xcconfig). A launch argument `-server http://…`
        // points a debug build at another one, such as a local server.
        let built = Bundle.main.object(forInfoDictionaryKey: "TabiServer") as? String ?? ""
        let server = UserDefaults.standard.string(forKey: "server") ?? (built.isEmpty ? "http://localhost:8787" : built)
        base = URL(string: server) ?? URL(string: "http://localhost:8787")!
        let cfg = URLSessionConfiguration.default
        cfg.httpCookieStorage = .shared
        cfg.httpShouldSetCookies = true
        cfg.timeoutIntervalForRequest = 60
        cfg.urlCache = .shared
        session = URLSession(configuration: cfg)
    }

    func url(_ path: String) -> URL { URL(string: path, relativeTo: base)!.absoluteURL }

    private func request(_ path: String, body: [String: Any]? = nil, json: Data? = nil, timeout: TimeInterval? = nil) async throws -> Data {
        var req = URLRequest(url: url(path))
        if let json = try json ?? body.map({ try JSONSerialization.data(withJSONObject: $0) }) {
            req.httpMethod = "POST"
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = json
        }
        if let timeout { req.timeoutInterval = timeout }
        let (data, resp) = try await session.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        switch code {
        case 200: return data
        case 401: throw APIError.unauthorized
        case 404: throw APIError.gone
        case 400, 403, 429:
            let msg = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["error"] as? String
            throw APIError.wrongPassword(msg ?? "Error \(code)")
        default: throw APIError.http(code)
        }
    }

    func me() async throws { _ = try await request("/api/me") }

    func login(password: String) async throws { _ = try await request("/login", body: ["password": password]) }

    func logout() {
        for c in HTTPCookieStorage.shared.cookies(for: base) ?? [] { HTTPCookieStorage.shared.deleteCookie(c) }
    }

    var hasCookie: Bool { !(HTTPCookieStorage.shared.cookies(for: base) ?? []).isEmpty }

    /// A message may carry `image` (base64 JPEG). `lang` is what a photo sent without a question is translated into;
    /// `tz` is the phone's time zone, so "today" is the user's day wherever they are.
    func startChat(model: String, messages: [[String: String]]) async throws -> String {
        let data = try await request("/api/chat", body: ["model": model, "lang": Photo.language,
                                                         "tz": TimeZone.current.identifier, "video": true, "messages": messages])
        guard let id = (try JSONSerialization.jsonObject(with: data) as? [String: Any])?["job"] as? String else {
            throw APIError.http(0)
        }
        return id
    }

    /// Long-poll: the server answers as soon as there is news, or after about 20 s.
    func poll(job: String, from: Int) async throws -> JobPage {
        try JSONDecoder().decode(JobPage.self, from: try await request("/api/job/\(job)?from=\(from)"))
    }

    func sendLocation(job: String, location: CLLocation?) async {
        var body: [String: Any] = ["job": job]
        if let l = location {
            body["lat"] = l.coordinate.latitude
            body["lon"] = l.coordinate.longitude
            body["acc"] = l.horizontalAccuracy
        } else {
            body["error"] = "unavailable"
        }
        _ = try? await request("/api/location", body: body)
    }

    func stop(job: String) async { _ = try? await request("/api/stop", body: ["job": job]) }

    /// Throws `APIError.gone` when the server no longer has the clip (it keeps one for a day).
    func video(_ id: String) async throws -> VideoState {
        try JSONDecoder().decode(VideoState.self, from: try await request("/api/video/\(id)"))
    }

    func clip(_ id: String) async throws -> Data { try await request("/api/video/\(id).mp4") }

    func stopVideo(_ id: String) async { _ = try? await request("/api/video/stop", body: ["id": id]) }

    // Chats saved under a name.
    private func named(_ path: String, _ name: String) -> String {
        path + "?name=" + (name.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? "")
    }

    func savedChats(name: String) async throws -> [SavedChat] {
        struct List: Decodable { let chats: [SavedChat] }
        return try JSONDecoder().decode(List.self, from: try await request(named("/api/chats", name))).chats
    }

    /// Throws `APIError.gone` when this name never had the chat.
    func savedChat(name: String, id: String, timeout: TimeInterval? = nil) async throws -> SavedChat {
        try JSONDecoder().decode(SavedChat.self, from: try await request(named("/api/chats/" + id, name), timeout: timeout))
    }

    func save(_ chat: SavedChat, name: String) async throws {
        struct Body: Encodable { let name: String; let chat: SavedChat }
        _ = try await request("/api/chats/save", json: try JSONEncoder().encode(Body(name: name, chat: chat)))
    }

    func deleteSaved(name: String, id: String) async throws {
        _ = try await request("/api/chats/delete", body: ["name": name, "id": id])
    }
}
