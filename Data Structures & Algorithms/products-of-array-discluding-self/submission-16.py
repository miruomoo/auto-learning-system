class Solution:
    def productExceptSelf(self, nums: List[int]) -> List[int]:
        res = [1] * len(nums)
        prefix = [1] * len(nums)
        suffix = [1] * len(nums)

        prefix[0] = nums[0]
        for i in range(1, len(prefix)):
            prefix[i] = nums[i] * prefix[i - 1]
        
        suffix[-1] = nums[-1]
        for i in range(len(suffix) - 2, -1, -1):
            suffix[i] = nums[i] * suffix[i + 1]

        for i in range(len(nums)):
            if i == 0:
                res[i] = suffix[i + 1]
            elif i == len(nums) - 1:
                res[i] = prefix[i - 1]
            else:
                res[i] = prefix[i - 1] * suffix[i + 1]

        return res
#T: O(N)
#S: O(N)