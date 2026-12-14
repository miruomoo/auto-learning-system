class Solution:
    def topKFrequent(self, nums: List[int], k: int) -> List[int]:
        count = Counter(nums)
        buckets = [[] for i in range(len(nums) + 1)]

        for key, val in count.items():
            buckets[val].append(key)

        res = []
        for i in range(len(buckets) - 1, -1, -1):
            if len(res) == k:
                return res
            for num in buckets[i]:
                res.append(num)

#T: O(N)
#S: O(N)