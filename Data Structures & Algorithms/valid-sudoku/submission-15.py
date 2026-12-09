class Solution:
    def isValidSudoku(self, board: List[List[str]]) -> bool:
        rows = defaultdict(set)
        cols = defaultdict(set)
        boxes = defaultdict(set) # (r // 3, c // 3)

        for r in range(9):
            for c in range(9):
                if board[r][c] != ".":
                    num = int(board[r][c])
                    if num in rows[r] or num in cols[c] or num in boxes[(r // 3, c // 3)]:
                        return False
                    rows[r].add(num)
                    cols[c].add(num)
                    boxes[(r // 3, c // 3)].add(num)

        return True

#T: O(M * N)
#S: O(M * N)