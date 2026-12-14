import Testing

@testable import LeakSheet

@Suite("Era colour cache eviction")
struct EraColorCacheTests {
    private func makeCache(_ count: Int, prefix: String = "k") -> ([String: [Double]], [String]) {
        var cache: [String: [Double]] = [:]
        var order: [String] = []
        for i in 0..<count {
            let key = "\(prefix)\(i)"
            cache[key] = [0.1, 0.2, 0.3]
            order.append(key)
        }
        return (cache, order)
    }

    @Test func `under the limit nothing is evicted`() {
        var (cache, order) = makeCache(EraColorExtractor.cacheLimit)
        EraColorExtractor.evict(cache: &cache, insertionOrder: &order)
        #expect(cache.count == EraColorExtractor.cacheLimit)
        #expect(order.count == EraColorExtractor.cacheLimit)
    }

    @Test func `the newest entry survives when the cache overflows`() {
        var (cache, order) = makeCache(EraColorExtractor.cacheLimit)
        cache["fresh"] = [0.9, 0.9, 0.9]
        order.append("fresh")

        EraColorExtractor.evict(cache: &cache, insertionOrder: &order)

        #expect(cache["fresh"] != nil)
        #expect(cache["k0"] == nil, "oldest entry should go first")
        #expect(cache.count == EraColorExtractor.cacheLimit)
        #expect(order.first == "k1")
    }

    @Test func `eviction drops oldest-first across several overflows`() {
        var (cache, order) = makeCache(EraColorExtractor.cacheLimit)
        for i in 0..<5 {
            cache["new\(i)"] = [0.5, 0.5, 0.5]
            order.append("new\(i)")
            EraColorExtractor.evict(cache: &cache, insertionOrder: &order)
        }
        #expect(cache.count == EraColorExtractor.cacheLimit)
        for i in 0..<5 {
            #expect(cache["k\(i)"] == nil, "k\(i) was among the five oldest")
            #expect(cache["new\(i)"] != nil, "new\(i) was just written")
        }
    }

    @Test func `an insertion order shorter than the cache does not trap`() {
        var (cache, _) = makeCache(EraColorExtractor.cacheLimit + 50)
        var order: [String] = ["k0"]
        EraColorExtractor.evict(cache: &cache, insertionOrder: &order)
        #expect(cache["k0"] == nil)
        #expect(order.isEmpty)
        #expect(cache.count == EraColorExtractor.cacheLimit + 49)
    }

    @Test func `an empty insertion order against a full cache is a no-op, not a crash`() {
        var (cache, _) = makeCache(EraColorExtractor.cacheLimit + 1)
        var order: [String] = []
        EraColorExtractor.evict(cache: &cache, insertionOrder: &order)
        #expect(cache.count == EraColorExtractor.cacheLimit + 1)
    }
}
