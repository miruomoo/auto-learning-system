class Solution:
    def isHappy(self, n: int) -> bool:
        visit = set()
        
        while n != 1:
            cur = 0
            for i in str(n):
                cur += (int(i) ** 2)
            if cur in visit:
                return False
            visit.add(cur)
            n = cur

        return True