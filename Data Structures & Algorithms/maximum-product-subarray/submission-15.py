class Solution:
    def maxProduct(self, nums: List[int]) -> int:
        if len(nums) == 1:
            return nums[0]
            
        res = 0
        curMax = 0
        curMin = 0
        
        for num in nums:
            temp = curMax
            curMax = max(curMax * num, curMin * num, num)
            curMin = min(curMin * num, temp * num, num)
            res = max(res, curMax, curMin)

        return res

#T: O(N)
#S: O(1)