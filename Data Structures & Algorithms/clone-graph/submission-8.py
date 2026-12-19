"""
# Definition for a Node.
class Node:
    def __init__(self, val: int = 0, neighbors: Optional[List['Node']] = None):
        self.val = val
        self.neighbors = neighbors if neighbors is not None else []
"""

class Solution:
    def cloneGraph(self, node: Optional['Node']) -> Optional['Node']:
        if not node:
            return None

        cloneMap = {}

        def dfs(node):
            if node in cloneMap:
                return cloneMap[node]
            
            cloneMap[node] = Node(node.val)

            for nei in node.neighbors:
                cloneMap[node].neighbors.append(dfs(nei))

            return cloneMap[node]

        return dfs(node)
