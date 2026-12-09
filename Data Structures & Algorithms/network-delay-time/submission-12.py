class Solution:
    def networkDelayTime(self, times: List[List[int]], n: int, k: int) -> int:
        graph = defaultdict(list)

        for u, v, t in times:
            graph[u].append([t, v])

        minHeap = [[0, k]]
        visit = set()
        res = 0

        while minHeap:
            time, node = heapq.heappop(minHeap)
            if node in visit:
                continue

            res = time
            visit.add(node)

            for neiTime, nei in graph[node]:
                if nei not in visit:
                    heapq.heappush(minHeap, [time + neiTime, nei])

        return res if len(visit) == n else -1

#T: O(E log V)
#S: O(V + E)
