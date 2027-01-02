"""Review budget on a pull request that moves a gitlink, counted in a blobless clone as CI does."""
import unittest

import test_atlas_review_budget as base


class GitlinkReviewBudgetTest(unittest.TestCase):
    setUp, git, commit, fails = (base.ReviewBudgetTestCase.setUp, base.ReviewBudgetTestCase.git,
                                 base.ReviewBudgetTestCase.commit, base.ReviewBudgetTestCase.fails)

    def pin(self, parent: str, member: str) -> str:
        """A commit of `parent`'s tree with `repos/member` pinned at `member`, a commit no fetch can supply."""
        env = {"GIT_INDEX_FILE": str(self.root / "index")}
        self.git("read-tree", parent, env=env)
        self.git("update-index", "--add", "--cacheinfo", f"160000,{member},repos/member", env=env)
        return self.git("commit-tree", self.git("write-tree", env=env), "-p", parent, "-m", "pin")

    def test_a_blobless_clone_does_not_fetch_the_commit_a_gitlink_names(self) -> None:
        default = self.pin(self.commit({"a.rs": base.lines(5, "o")}), "1" * 40)
        tip = self.pin(self.commit({"a.rs": base.lines(5, "n")}, default), "2" * 40)
        self.git("update-ref", "refs/heads/main", tip)
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.git("config", "uploadpack.allowFilter", "true")
        clone = self.root / "clone"
        self.git("clone", "-q", "--filter=blob:none", "--no-checkout", self.root.as_uri(), str(clone))
        self.assertEqual(self.fails(tip, clone, base=default, default=default), [])


if __name__ == "__main__":
    unittest.main()
