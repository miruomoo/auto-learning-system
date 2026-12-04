class Solution:
    def canFinish(self, numCourses: int, prerequisites: List[List[int]]) -> bool:
        graph = defaultdict(list)

        for c, p in prerequisites:
            graph[c].append(p)

        visit = set()
        path = set()

        def dfs(c):
            if c in visit:
                return True
            if c in path:
                return False

            path.add(c)
            for p in graph[c]:
                if not dfs(p):
                    return False
            path.remove(c)
            visit.add(c)
            return True

        for i in range(numCourses):
            if not dfs(i):
                return False
        return True

#T: O(V + E)
#S: O(V + E)