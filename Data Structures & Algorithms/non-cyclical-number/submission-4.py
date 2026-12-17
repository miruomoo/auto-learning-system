class Solution:
    def isHappy(self, n: int) -> bool:
        numSet = set()

        while n != 1:
            if n in numSet:
                return False
            numSet.add(n)
            n = str(n)
            temp = 0
            for i in n:
                temp += int(i) ** 2
            n = temp

        return True