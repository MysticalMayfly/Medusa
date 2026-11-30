import unittest

from app.firebase_catalogue import build_catalogue


class FirebaseCatalogueTest(unittest.TestCase):
    def test_builds_titles_and_overlays_only_the_selected_profile(self):
        records = {'MD000001': {'medusa_id': 'MD000001', 'kind': 'movie', 'title': 'Film', 'year': 2026, 'genres': 'Horror',
                                'main_platform_id': 'PF01', 'platforms': [{'id': 'PF01', 'name': 'Example'}],
                                'offers': [{'type': 'FREE', 'link': 'https://example.com', 'justwatch_tag': 'ex', 'justwatch_platform': 'Example'}]}}
        marks = {'MD000001': {'watched': True, 'interested': True}}
        data = build_catalogue(records, marks, today='2026-11-30')
        self.assertTrue(data['titles'][0]['watched'])
        self.assertTrue(data['titles'][0]['interested'])
        self.assertEqual(data['platforms'][0]['slug'], 'PF01')
        self.assertEqual(data['services'][0]['code'], 'ex')
        self.assertEqual(data['list_items'][0][:2], [2026, 2])

    def test_mixed_paid_and_free_offers_do_not_label_the_entire_service_free(self):
        offers = [{'type': kind, 'link': 'https://example.com', 'justwatch_tag': 'ex', 'justwatch_platform': 'Example'} for kind in ('FREE', 'FLATRATE')]
        records = {'MD000001': {'medusa_id': 'MD000001', 'kind': 'movie', 'title': 'Film', 'offers': offers}}
        self.assertFalse(build_catalogue(records, {}, today='2026-11-30')['services'][0]['free'])


if __name__ == '__main__':
    unittest.main()
