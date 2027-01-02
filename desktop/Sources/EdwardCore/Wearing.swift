import Foundation

/// The shape Edward has on (`wearing` in /api/mind/now): whatever he molded, as
/// he wrote it. Nothing here reads it; it goes to his body as JSON.
public struct Wearing: Decodable, Equatable, Sendable {
    /// The shape as JSON text, keys sorted, so the same shape is the same text.
    public var shape: String
    public var name: String?

    private enum Key: String, CodingKey { case shape, name }

    public init(shape: String, name: String? = nil) {
        self.shape = shape
        self.name = name
    }

    public init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Key.self)
        // Odd or missing is "null", himself: his state must never fail to read over his looks.
        let any = (try? box.decode(AnyJSON.self, forKey: .shape)) ?? .null
        shape = (try? JSONEncoder.sorted.encode(any)).map { String(decoding: $0, as: UTF8.self) } ?? "null"
        name = try? box.decode(String.self, forKey: .name)
    }

    fileprivate indirect enum AnyJSON: Codable {
        case null, bool(Bool), number(Double), string(String), list([AnyJSON]), object([String: AnyJSON])

        init(from decoder: Decoder) throws {
            let box = try decoder.singleValueContainer()
            if box.decodeNil() { self = .null }
            else if let v = try? box.decode(Bool.self) { self = .bool(v) }
            else if let v = try? box.decode(Double.self) { self = .number(v) }
            else if let v = try? box.decode(String.self) { self = .string(v) }
            else if let v = try? box.decode([AnyJSON].self) { self = .list(v) }
            else { self = .object(try box.decode([String: AnyJSON].self)) }
        }

        func encode(to encoder: Encoder) throws {
            var box = encoder.singleValueContainer()
            switch self {
            case .null: try box.encodeNil()
            case .bool(let v): try box.encode(v)
            case .number(let v): try box.encode(v)
            case .string(let v): try box.encode(v)
            case .list(let v): try box.encode(v)
            case .object(let v): try box.encode(v)
            }
        }
    }
}

/// What he asked of his body (`moving`): the Mac takes the face he put on. It
/// goes to his body as JSON, a feeling in words or his own numbers.
public struct Moving: Decodable, Equatable, Sendable {
    public var face: String?

    private enum Key: String, CodingKey { case face, show }

    public init(face: String? = nil) { self.face = face }

    public init(from decoder: Decoder) throws {
        let show = try? decoder.container(keyedBy: Key.self).nestedContainer(keyedBy: Key.self, forKey: .face)
            .decode(Wearing.AnyJSON.self, forKey: .show)
        face = show.flatMap { try? JSONEncoder.sorted.encode($0) }.map { String(decoding: $0, as: UTF8.self) }
    }
}

private extension JSONEncoder {
    static var sorted: JSONEncoder {
        let e = JSONEncoder()
        e.outputFormatting = [.sortedKeys]
        return e
    }
}
