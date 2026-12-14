import unittest
from unittest.mock import patch
import nba

class StudyTests(unittest.TestCase):
    def test_price(self):
        d = nba.D
        self.assertEqual(nba.cost(d('.42'),d('.51'),d('.05')),d('9.80495'))
        self.assertGreater(nba.cost(d('.5'),d('.5'),d('.05')),10)

    def test_opposite_and_recheck(self):
        market = dict(slug='nba-tor-cha-2026-12-14',sportsMarketType='moneyline',
                      acceptingOrders=True,orderMinSize=5,outcomes='["Raptors","Hornets"]',
                      clobTokenIds='["tor","cha"]',feesEnabled=True,feeSchedule=dict(rate=.05,exponent=1))
        event = 'KXNBAGAME-26DEC14TORCHA'
        with patch('nba.get',return_value=[market]), patch('nba.time.sleep'), patch('nba.quote',return_value=(nba.D('.4'),nba.D('.5'))) as q:
            rows=nba.inspect_game((event,[event+'-TOR',event+'-CHA']))['quotes']
            self.assertEqual(q.call_count,2)
            self.assertEqual(rows[0]['token'],'tor')
            self.assertIn('cost',rows[0])
            q.side_effect=[(nba.D('.4'),nba.D('.5')),None,None]
            self.assertNotIn('cost',nba.inspect_game((event,[event+'-TOR',event+'-CHA']))['quotes'][0])

    def test_both_lose(self):
        trade=dict(ticker='test',slug='game',token='tor',cost='9.5')
        with patch('nba.get',side_effect=[{'market':dict(status='finalized',settlement_value_dollars='0')},
            [dict(slug='game',closed=True,umaResolutionStatus='resolved',clobTokenIds='["tor","cha"]',outcomePrices='["0","1"]')]]):
            nba.settle(trade)
            self.assertEqual(nba.D(trade['pnl']),nba.D('-9.5'))
