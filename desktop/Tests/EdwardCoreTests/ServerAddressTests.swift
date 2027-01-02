import EdwardCore
import Testing

@Suite struct ServerAddressTests {
    @Test func whatIsTypedBecomesAnOrigin() {
        func said(_ s: String) -> String? { ServerAddress.parse(s)?.absoluteString }
        #expect(said("edward.example.com") == "https://edward.example.com")
        #expect(said(" https://edward.example.com/today ") == "https://edward.example.com")
        #expect(said("localhost:3000") == "http://localhost:3000")
        #expect(said("My-Mac.local:3000") == "http://my-mac.local:3000")
        #expect(said("10.0.0.5:3000") == "http://10.0.0.5:3000")
        #expect(said("http://localhost:3000") == ServerAddress.usual.absoluteString)
    }

    @Test func anythingElseIsRefused() {
        for s in ["", "   ", "my mac", "ftp://edward.example.com", "https://", "https://me:secret@edward.example.com"] {
            #expect(ServerAddress.parse(s) == nil, "\(s)")
        }
    }
}
