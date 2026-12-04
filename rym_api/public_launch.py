"""Local production notices and single-shot format selection; no AI calls here."""
import random
import threading
import time

BUDGET = [
 ('Funding alignment', 'Your roast is approved in principle. The principle is funded. The roast is not.'),
 ('Cost optimisation success', 'AI expenditure has stopped completely. Unfortunately, so has AI.'),
 ('Strategic pause', 'The roadmap remains green. The wallet does not.'),
 ('Business continuity', 'The AI is on unpaid leave. Finance calls this a retention strategy.'),
 ('Budget governance', 'We have escalated the invoice to the entire executive board. He is making coffee.'),
 ('Resource planning', 'Our one-person steering committee has discovered a second stakeholder: the electricity bill.'),
 ('Financial transformation', 'We automated everything except paying for the automation.'),
 ('Delivery update', 'Comedy is fully aligned with next quarter, pending the existence of next quarter’s budget.'),
 ('Operational excellence', 'We achieved zero AI spend. Please do not ask about output.'),
 ('Risk acceptance', 'The risk of running out of money has been successfully converted into an incident.'),
 ('Procurement update', 'The purchase request is with Finance. Finance is also the developer.'),
 ('Headcount review', 'We would hire a budget manager, but that would require a budget.'),
 ('Innovation pipeline', 'Your joke is ready for funding. Funding is ready for a meeting.'),
 ('Executive decision', 'The AI is still strategically important, just not financially present.'),
 ('Capacity optimisation', 'The entire writers’ room has been replaced with a polite notice.'),
 ('Governance milestone', 'The spending ceiling has been reached. It is now our most successful deliverable.'),
 ('Financial visibility', 'The budget is no longer a forecast. It is a historical document.'),
 ('Change freeze', 'Finance approved a freeze. The AI took that quite literally.'),
 ('Roadmap dependency', 'The next scene depends on an external service called Having Money.'),
 ('Benefits realisation', 'Our return on investment is currently returning nothing to the model.'),
 ('Approvals pending', 'The purchase request is awaiting approval from the person who submitted it.'),
 ('Cash flow', 'The flow part is working perfectly. We are investigating the cash part.'),
 ('Quarterly review', 'Comedy has met its target. Funding has missed its meeting.'),
 ('Executive visibility', 'The budget is now visible to everyone. There is nothing left to see.'),
 ('Capacity planning', 'The writers are available in theory, which is currently our cheapest resource.'),
 ('Budget reconciliation', 'The invoice has been reconciled with reality. Reality won.'),
 ('Transformation update', 'We have successfully migrated from paid intelligence to unpaid silence.'),
 ('Programme closure', 'The project is green because the remaining budget can no longer change.'),
 ('Operational pause', 'The AI is not broken. It has merely adopted our financial strategy.'),
 ('Efficiency milestone', 'We reduced the cost per non-existent film to zero.'),
 ('Governance success', 'There are no outstanding approvals. There are also no outstanding funds.'),
 ('Talent strategy', 'Our entire staff has volunteered to wait for the budget.'),
 ('Spend control', 'The model is on a strict spending diet. It is currently fasting.'),
 ('Financial incident', 'We have identified the root cause: an unusually real invoice.'),
 ('Delivery assurance', 'Your film is fully funded emotionally.'),
 ('Portfolio review', 'The funding backlog is prioritised above the comedy backlog. Neither has funding.'),
 ('Procurement freeze', 'Finance has frozen the credits. Engineering has been asked not to make them feel cold.'),
 ('Board decision', 'The board voted unanimously to wait. Attendance was one.'),
 ('Strategic silence', 'The AI is demonstrating exceptional restraint. This is what no tokens sounds like.'),
 ('End of quarter', 'We would celebrate with cake, but it is in the same budget.'),
]
FACT = 'The AI budget is exhausted. New AI comedy is temporarily unavailable. ReplaceYourManager is an independent, self-funded project operated by one human (1 FTE) on a best-effort basis. Existing published films remain available. No restart date is guaranteed.'

class Notices:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.lock = threading.Lock()
        self.last = None
    def budget(self):
        with self.lock:
            choice = self.rng.choice([x for x in BUDGET if x != self.last])
            self.last = choice
        return {'code':'out_of_office', 'title':choice[0], 'error':choice[1], 'detail':FACT}

class BudgetCircuit:
    def __init__(self, cooldown=900, clock=time.monotonic):
        self.cooldown, self.clock = cooldown, clock
        self.until = 0
        self.lock = threading.Lock()
    def blocked(self):
        with self.lock:
            return self.clock() < self.until
    def trip(self):
        with self.lock:
            self.until = self.clock() + self.cooldown

def error_kind(exc):
    text = str(exc).lower()
    if any(x in text for x in ('budgetexceeded','budget_exceeded','budget exceeded','budget has been exceeded','budget is exceeded','budget has been crossed','insufficient_quota','out of credits','credit balance','maximum budget','max budget')) or ('budget' in text and any(x in text for x in ('exceed','crossed','exhausted','used up'))):
        return 'budget'
    if 'http 429' in text or 'rate limit' in text:
        return 'rate_limit'
    return 'unavailable'

def choose_format(value, question):
    if value in ('quick','sketch','sitcom'): return value
    if value != 'auto': raise ValueError('Unknown production format')
    # Cheap heuristic, not another paid classification call.
    return 'sketch' if len(question.split()) > 18 else 'quick'
