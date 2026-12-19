# Review a pull request in GitHub Actions

The [composite action](../action.yml) reads local Git objects with Python 3.10+ and Git on a Linux runner. It creates an HTML report, a JSON report and a count summary. It needs no token of its own. It adds no comments to the pull request.

The workflow pins [the published action](https://github.com/MacHatter1/rattle-diff/tree/dddeee343e557e64b11a9eea7e959f5096187835) by its full commit ID. Review that revision before enabling it in your project. Use a reviewed version outside the pull request checkout so contributors cannot replace the code doing the scan. The checkout, Python and artifact actions in the example use pinned releases.

```yaml
name: Rattle contract review
on: pull_request
permissions:
  contents: read

jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
        with:
          python-version: "3.14"
      - id: contracts
        uses: MacHatter1/rattle-diff@dddeee343e557e64b11a9eea7e959f5096187835
        with:
          base: ${{ github.event.pull_request.base.sha }}
          head: ${{ github.event.pull_request.head.sha }}
          fail-on: high
      - name: Save the review even when the policy fails
        if: ${{ always() && steps.contracts.outputs.html != '' }}
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: rattle-contract-review
          path: |
            ${{ steps.contracts.outputs.html }}
            ${{ steps.contracts.outputs.json }}
          retention-days: 7
```

The example compares the base branch tip and PR head exactly. For a merge-base comparison, provide the full commit ID of the common ancestor as `base`. Both objects must already be available. The [checkout action](https://github.com/actions/checkout) fetches one commit by default, so the workflow requests the complete history.

| Input | Required | Behavior |
| --- | --- | --- |
| `base`, `head` | Yes | Full lowercase commit IDs. Both 40- and 64-digit object IDs are supported. |
| `fail-on` | No | `never` (default), `high`, `review` or `any`. |

Outputs are the counts `changes`, `high`, `review`, `note`, `examples` and the absolute report paths `html` and `json` under the runner's temporary directory. The action writes the files before applying the policy. Download the artifact to view its HTML locally.

## Boundaries

Use the ordinary `pull_request` event with read-only permissions. Keep the action implementation and runner environment trusted. The scanner imports only its own code and Python's standard library, reads Git blobs directly and skips project compilation. Only fixed labels, validated commit IDs and counts enter the [workflow summary](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands). Reviewed file contents appear in the report artifacts. Choose access and retention appropriate to your code.

The local suite exercises the action entry point against real temporary commits, including a workspace path with spaces and a checkout containing a conflicting Python module. The [hosted integration job](../.github/workflows/check.yml) invokes the pinned action against two temporary Git revisions of the examples and checks the reports.
