"""A small, made-up annual report that uses the kinds of HTML real filings use.

Real filings are megabytes long. This one has the same ingredients in a few
dozen lines: hidden machine-readable data, a table of contents, headings
written three different ways, page numbers, and a financial table.
"""

MDA = "Management's Discussion and Analysis of Financial Condition and Results of Operations"

RISKS = [
    f"Risk {number}: demand for widgets depends on consumer confidence, the price of steel, "
    "and the willingness of retailers to carry our products. A decline in any of these could "
    "reduce our revenue, and we may not be able to cut our costs quickly enough to make up for "
    "it. We have described this risk at some length so that the section is long enough to "
    "need more than one passage."
    for number in range(1, 7)
]

SAMPLE_10K_HTML = f"""<html>
<head><title>exmp-20241231</title><style>div {{ margin: 0 }}</style></head>
<body>
<div style="display:none"><ix:header><ix:hidden>HIDDEN-XBRL-FACTS</ix:hidden></ix:header></div>

<div>UNITED STATES SECURITIES AND EXCHANGE COMMISSION</div>
<div>FORM 10-K</div>
<div>Example Corp</div>
<div>For the fiscal year ended December 31, 2024</div>

<div>TABLE OF CONTENTS</div>
<table>
  <tr><td>Item 1.</td><td>Business</td><td>1</td></tr>
  <tr><td>Item 1A.</td><td>Risk Factors</td><td>2</td></tr>
  <tr><td>Item 7.</td><td>{MDA}</td><td>3</td></tr>
</table>

<div>PART I</div>
<div><span style="font-weight:700">Item 1.&#160;&#160;&#160;&#160;Business</span></div>
<div>Example Corp designs, makes and sells widgets to customers in forty
countries.</div>
<div>The Company was founded in 1985 and employs about 2,000 people.</div>
<div>1</div>
<div><a href="#toc">Table of Contents</a></div>

<table><tr><td>Item 1A.</td><td>Risk Factors</td></tr></table>
{"".join(f"<div>{risk}</div>" for risk in RISKS)}
<div>2</div>

<div>PART II</div>
<div><span>Item 7.</span><span> {MDA}</span></div>
<div>Revenue grew 10% because we sold more widgets at higher prices.</div>
<table>
  <tr><td></td><td>2024</td><td></td><td>2023</td></tr>
  <tr><td>Revenue</td><td>$</td><td>1,100</td><td>$</td><td>1,000</td></tr>
  <tr><td>Net income</td><td>$</td><td>120</td><td>$</td><td>95</td></tr>
</table>
</body>
</html>"""

# Some companies (Chevron is one) print the heading of a risk in bold at the
# start of its first paragraph, with no full stop and no line break after it.
RUN_IN_RISKS = [
    (heading, f"{opening} We sell widgets in forty countries. Any loss could reduce our revenue.")
    for heading, opening in [
        ("We are exposed to the price of steel", "Steel is what widgets are made of."),
        ("Our only factory could be damaged by a flood", "The factory stands beside a river."),
        ("Attacks on our computer systems could expose data", "We hold many addresses."),
        ("Our business subjects us to liability risks from lawsuits", "Widgets can break."),
        ("New tariffs could raise our costs", "Half of our parts cross a border."),
        ("Changes in tax laws may expose us to additional tax", "Tax laws change often."),
    ]
]
RUN_IN_MDA = ("Results of the year", "Revenue grew 10% because we sold more widgets.")


def _run_in(heading: str, body: str) -> str:
    return (
        f'<div><span style="font-weight:700">{heading} </span>'
        f'<span style="font-weight:400">{body}</span></div>'
    )


# The report above with these risks, and with a paragraph that opens in bold in Item 7 too.
RUN_IN_10K_HTML = SAMPLE_10K_HTML.replace(
    "".join(f"<div>{risk}</div>" for risk in RISKS),
    "<div>GENERAL RISK FACTORS</div>" + "".join(_run_in(*risk) for risk in RUN_IN_RISKS),
).replace(
    "<div>Revenue grew 10% because we sold more widgets at higher prices.</div>",
    _run_in(*RUN_IN_MDA),
)
