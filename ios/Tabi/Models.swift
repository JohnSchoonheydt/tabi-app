import Foundation
import SwiftData

@Model
final class Chat {
    var id: UUID = UUID()
    var title: String = ""
    var created: Date = Date()
    // Not called `updated`: Core Data has a flag of that name on every object, and after a save the date read
    // back as 1 January 2001 until the next launch. The stored column keeps its old name, so nothing is lost.
    @Attribute(originalName: "updated") var changed: Date = Date()
    var model: String = "qwen"
    @Relationship(deleteRule: .cascade, inverse: \Message.chat) var messages: [Message] = []

    init() {}

    /// The model a new chat starts with: the one last chosen in the menu, or Muse. (Not the older key "lastModel",
    /// which also held Qwen for people who never chose.)
    static var pickedModel: String {
        get { UserDefaults.standard.string(forKey: "pickedModel") ?? "muse" }
        set { UserDefaults.standard.set(newValue, forKey: "pickedModel") }
    }

    var sorted: [Message] { messages.sorted { $0.order < $1.order } }

    // For saving under a name (Sync.swift): the id as the server writes it, the time of the last change in
    // milliseconds (the newer copy of a chat wins), and whether an answer is still coming in.
    var key: String { id.uuidString.lowercased() }
    var stamp: Int { Int((changed.timeIntervalSince1970 * 1000).rounded()) }
    var busy: Bool { messages.contains { $0.jobID != nil } }
}

@Model
final class Message {
    var id: UUID = UUID()
    var role: String = "user"          // "user" or "assistant"
    var content: String = ""
    var order: Int = 0
    var created: Date = Date()
    var error: String?
    var placesData: Data?
    var statsData: Data?
    @Attribute(.externalStorage) var imageData: Data?   // a photo sent with this message (user messages)
    var remotePhoto: Bool = false                       // sent with a photo from another device: the photo is not here
    var overlayData: Data?                              // where the photo's text is and its translation (answers)
    var hasVideo: Bool = false                          // the answer comes with a clip, here or on another device
    var videoID: String?                                // the server's id of the clip, until it is here or has failed
    var videoState: String?                             // "waiting", "making", or why there is no clip
    @Attribute(.externalStorage) var videoData: Data?   // the clip (MP4); never sent to another device
    var jobID: String?                  // set while an answer is still coming in
    var jobNext: Int = 0
    var chat: Chat?

    init(role: String, content: String, order: Int) {
        self.role = role
        self.content = content
        self.order = order
    }

    var places: [Place] {
        get { placesData.flatMap { try? JSONDecoder().decode([Place].self, from: $0) } ?? [] }
        set { placesData = try? JSONEncoder().encode(newValue) }
    }

    var overlay: [TextBlock] {
        get { overlayData.flatMap { try? JSONDecoder().decode([TextBlock].self, from: $0) } ?? [] }
        set { overlayData = try? JSONEncoder().encode(newValue) }
    }

    var stats: Stats? {
        get { statsData.flatMap { try? JSONDecoder().decode(Stats.self, from: $0) } }
        set { statsData = try? JSONEncoder().encode(newValue) }
    }
}

struct Place: Codable, Hashable, Identifiable {
    var name: String
    var maps: String
    var img: String?
    var lat: Double?
    var lon: Double?
    var id: String { name }
}

struct Stats: Codable, Hashable {
    var model: String
    var first: Double
    var answer: Double
    var total: Double
    var tokOut: Int
    var tokIn: Int
    var tps: Double
    var load: Double
    var searches: Int
}
