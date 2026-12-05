class LRUCache:

    def __init__(self, capacity: int):
        self.cap = capacity
        self.cache = OrderedDict()

    def get(self, key: int) -> int:
        cache = self.cache
        if key in cache:
            cache.move_to_end(key, last=False)
            return cache[key]
        return -1

    def put(self, key: int, value: int) -> None:
        cache = self.cache
        cache[key] = value
        cache.move_to_end(key, last=False)
        if len(cache) > self.cap:
            cache.popitem(last=True)

#T: O(1)
#S: O(N)