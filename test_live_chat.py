import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import live_chat as chat


class LiveChatTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / 'chat.sqlite3'
        chat.initialize(self.db)

    def test_capture_deduplicates_and_resumes(self):
        message = {
            'id': 'm1',
            'snippet': {
                'type': 'textMessageEvent',
                'publishedAt': '2026-12-11T04:00:00Z',
                'textMessageDetails': {'messageText': 'Amran bagus'},
            },
        }
        deleted = {'id': 'd1', 'snippet': {'type': 'messageDeletedEvent',
                      'messageDeletedDetails': {'deletedMessageId': 'm1'}}}
        responses = [
            {'items': [{'liveStreamingDetails': {'activeLiveChatId': 'room'}}]},
            {'items': [message, message], 'nextPageToken': 'next', 'offlineAt': 'now'},
        ]
        with patch.object(chat, 'youtube', side_effect=responses):
            chat.capture(self.db, 'key', threading.Event())
        self.assertEqual(chat.summary(self.db)['captured'], 1)
        with patch.object(chat, 'youtube', side_effect=[responses[0], {'items': [deleted, message], 'offlineAt': 'now'}]) as client:
            chat.capture(self.db, 'key', threading.Event())
        self.assertEqual(client.call_args.kwargs['pageToken'], 'next')
        self.assertEqual(chat.summary(self.db)['captured'], 0)

    def test_analysis_tracks_independent_denominators(self):
        rows = [('1', '', 'both'), ('2', '', 'second'), ('3', '', 'unclear'), ('4', '', 'unrelated')]
        chat.store(self.db, rows)
        labels = [
            {'amran': 'positif', 'sugiono': 'negatif'},
            {'amran': 'netral', 'sugiono': 'positif'},
            {'amran': 'tidak jelas', 'sugiono': 'di luar topik'},
            {'amran': 'di luar topik', 'sugiono': 'di luar topik'},
        ]
        with patch.object(chat, 'classify', side_effect=labels):
            self.assertEqual(chat.analyze_once(self.db), 4)
        result = chat.summary(self.db)
        self.assertEqual((result['captured'], result['pending']), (4, 0))
        self.assertEqual(result['candidates']['amran'], {'positif': 1, 'negatif': 0, 'netral': 1, 'tidak jelas': 1})
        self.assertEqual(result['candidates']['sugiono'], {'positif': 1, 'negatif': 1, 'netral': 0, 'tidak jelas': 0})

    def test_failed_analysis_keeps_messages_pending(self):
        chat.store(self.db, [('1', '', 'some text')])
        with patch.object(chat, 'classify', side_effect=ValueError('Model gagal')):
            with self.assertRaises(ValueError):
                chat.analyze_once(self.db)
        self.assertEqual(chat.summary(self.db)['pending'], 1)

    def test_trend_uses_shared_cumulative_totals_and_message_time(self):
        chat.store(self.db, [
            ('later', '2026-12-11T07:05:17Z', 'Saya dukung Sugiono'),
            ('first', '2026-12-11T14:03:10+07:00', 'Saya dukung Amran'),
            ('neutral', '2026-12-11T07:04:11Z', 'Sepertinya Amran yang terpilih'),
            ('untimed', '', 'Saya dukung Amran'),
        ])
        chat.analyze_once(self.db)
        chat.store(self.db, [('pending', '2026-12-11T07:06:10Z', 'Saya dukung Sugiono')])

        self.assertEqual(chat.summary(self.db)['trend'], [
            ('2026-12-11T07:03:00Z', 1, 0),
            ('2026-12-11T07:04:00Z', 1, 0),
            ('2026-12-11T07:05:00Z', 1, 1),
        ])
        chat.store(self.db, [], removed=['first'])
        self.assertEqual(chat.summary(self.db)['trend'], [('2026-12-11T07:05:00Z', 0, 1)])

    def test_demo_runs_the_classifier_and_produces_a_changing_trend(self):
        with patch.object(chat, 'DEMO_DB', self.db):
            chat.seed_demo()
            chat.seed_demo()
        data = chat.summary(self.db)
        self.assertEqual(data['pending'], 0)
        self.assertGreaterEqual(len(data['trend']), 3)
        shares = {amran / (amran + sugiono) for _, amran, sugiono in data['trend']}
        self.assertGreater(len(shares), 1)

    def test_stance_is_candidate_specific_and_conservative(self):
        self.assertEqual(chat.classify('Saya dukung Amran, tapi Sugiono kurang meyakinkan'),
                         {'amran': 'positif', 'sugiono': 'negatif'})
        self.assertEqual(chat.classify('Sepertinya Sugiono yang terpilih')['sugiono'], 'netral')
        self.assertEqual(chat.classify('Kayaknya Amran yg jdi wapres')['amran'], 'netral')
        self.assertEqual(chat.classify('Amran, hmm')['amran'], 'tidak jelas')
        self.assertEqual(chat.classify('Kapan sidangnya mulai?')['amran'], 'di luar topik')
        self.assertEqual(chat.classify('Amran tidak layak')['amran'], 'negatif')


if __name__ == '__main__':
    unittest.main()
