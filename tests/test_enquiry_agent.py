import unittest
from unittest.mock import Mock, patch

from app.agents.enquiry_agent import assess_missing_information, extract_enquiry
from app.schemas.enquiry import EnquiryExtraction, RequestedItem


class EnquiryAgentTests(unittest.TestCase):
    def setUp(self):
        self.extraction = EnquiryExtraction(
            intent="quotation_request",
            requested_items=[
                RequestedItem(
                    product_query="ergonomic task chairs",
                    sku=None,
                    quantity=5,
                ),
                RequestedItem(
                    product_query="executive mesh chairs",
                    sku=None,
                    quantity=3,
                ),
            ],
            budget=None,
            requirements=[],
            summary="Customer requests a quotation for chairs.",
            destination_city=None,
        )

    def test_extracts_office_city_when_model_omits_it(self):
        conversation = (
            "We are furnishing our new office in Kochi.\n"
            "We need 5 ergonomic task chairs and 3 executive mesh chairs.\n"
            "Please prepare a quotation."
        )
        with patch(
            "app.agents.enquiry_agent.enquiry_chain",
            Mock(invoke=Mock(return_value=self.extraction)),
        ):
            result = extract_enquiry(conversation)

        self.assertEqual(result.destination_city, "Kochi")
        self.assertEqual(result.missing_information, [])

    def test_explicit_delivery_city_takes_precedence_over_office_city(self):
        conversation = (
            "We are furnishing our office in Kochi. "
            "Please deliver the chairs to Thrissur."
        )
        with patch(
            "app.agents.enquiry_agent.enquiry_chain",
            Mock(invoke=Mock(return_value=self.extraction)),
        ):
            result = extract_enquiry(conversation)

        self.assertEqual(result.destination_city, "Thrissur")

    def test_standalone_city_answers_pending_delivery_city(self):
        with patch(
            "app.agents.enquiry_agent.enquiry_chain",
            Mock(invoke=Mock(return_value=self.extraction)),
        ):
            result = extract_enquiry(
                "We need chairs.\nKochi",
                pending_information=["delivery city"],
            )

        self.assertEqual(result.destination_city, "Kochi")
        self.assertEqual(result.missing_information, [])

    def test_quotation_requires_product_quantity_and_delivery_city(self):
        extraction = self.extraction.model_copy(
            update={
                "requested_items": [
                    RequestedItem(
                        product_query="ergonomic task chairs",
                        sku=None,
                        quantity=None,
                    )
                ]
            }
        )

        self.assertEqual(
            assess_missing_information(extraction),
            ["quantity for ergonomic task chairs", "delivery city"],
        )

    def test_quotation_requires_at_least_one_product(self):
        extraction = self.extraction.model_copy(
            update={
                "requested_items": [],
                "destination_city": "Kochi",
            }
        )

        self.assertEqual(
            assess_missing_information(extraction),
            ["product or product description"],
        )

    def test_non_quotation_intents_do_not_require_quotation_fields(self):
        extraction = self.extraction.model_copy(
            update={
                "intent": "product_inquiry",
                "requested_items": [],
            }
        )

        self.assertEqual(assess_missing_information(extraction), [])


if __name__ == "__main__":
    unittest.main()
