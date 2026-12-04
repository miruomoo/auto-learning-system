class Solution:
    def networkDelayTime(self, times: List[List[int]], n: int, k: int) -> int:
        graph = defaultdict(list)

        for u, v, t in times:
            graph[u].append([t, v])

        visit = set()
        res = 0
        minHeap = [[0, k]]

        while minHeap:
            cost, node = heapq.heappop(minHeap)
            if node in visit:
                continue
            visit.add(node)
            res = cost

            for neiCost, nei in graph[node]:
                heapq.heappush(minHeap, [neiCost + cost, nei])

        return res if len(visit) == n else -1

