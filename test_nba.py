import unittest
from unittest.mock import patch
import nba

class StudyTests(unittest.TestCase):
    def test_price(self):
        d = nba.D
        self.assertEqual(nba.cost(d('.42'),d('.51'),d('.05')),d('9.80495'))
        self.assertGreater(nba.cost(d('.5'),d('.5'),d('.05')),10)

    def test_both_lose(self):
        trade=dict(ticker='test',slug='game',token='tor',cost='9.5')
        with patch('nba.get',side_effect=[{'market':dict(status='finalized',settlement_value_dollars='0')},
            [dict(slug='game',closed=True,umaResolutionStatus='resolved',clobTokenIds='["tor","cha"]',outcomePrices='["0","1"]')]]):
            nba.settle(trade)
            self.assertEqual(nba.D(trade['pnl']),nba.D('-9.5'))

    def test_freshness_and_confirmation(self):
        pairs=[('a-b-c','game','token',nba.D('.05'))]
        k={'a-b-c':[['.60','12']]}
        p={'token':dict(timestamp='100000',asks=[dict(price='.50',size='20')])}
        rows=list(nba.evaluate(pairs,k,p,100))
        self.assertEqual(len(rows),1)
        self.assertFalse(list(nba.evaluate(pairs,k,p,103)))
        state=dict(quotes=0,signals=0,fee_only=0,trades={})
        prev=nba.record(state,rows,{},100)
        self.assertFalse(state['trades'])
        prev=nba.record(state,rows,prev,103)
        self.assertFalse(state['trades'])
        nba.record(state,rows,prev,104)
        self.assertIn('a-b',state['trades'])
