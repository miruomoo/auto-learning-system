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
        nodeMap = {}

        def dfs(node):
            if node in nodeMap:
                return nodeMap[node]

            nodeMap[node] = Node(node.val)

            for nei in node.neighbors:
                nodeMap[node].neighbors.append(dfs(nei))

            return nodeMap[node]

        dfs(node)
        return nodeMap[node]