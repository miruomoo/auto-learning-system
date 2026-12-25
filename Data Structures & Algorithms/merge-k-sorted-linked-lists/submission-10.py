# Definition for singly-linked list.
# class ListNode:
#     def __init__(self, val=0, next=None):
#         self.val = val
#         self.next = next

class Solution:    
    def mergeKLists(self, lists: List[Optional[ListNode]]) -> Optional[ListNode]:
        minHeap = []
        counter = 0

        for l in lists:
            if l:
                heapq.heappush(minHeap, [l.val, counter, l])
                counter += 1

        dummy = ListNode()
        cur = dummy

        while minHeap:
            val, counter, node = heapq.heappop(minHeap)
            cur.next = node
            if node.next:
                heapq.heappush(minHeap, [node.next.val, counter, node.next])
                counter += 1
            cur = cur.next

        return dummy.next