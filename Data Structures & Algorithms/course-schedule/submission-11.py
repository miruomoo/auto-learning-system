class Solution:
    def canFinish(self, numCourses: int, prerequisites: List[List[int]]) -> bool:
        graph = defaultdict(list)

        for c, p in prerequisites:
            graph[c].append(p)

        visit = set()
        path = set()

        def dfs(course):
            if course in visit:
                return True
            if course in path:
                return False

            path.add(course)

            for p in graph[course]:
                if not dfs(p):
                    return False

            path.add(course)
            visit.add(course)

            return True

        for c in range(numCourses):
            if not dfs(c):
                return False

        return True