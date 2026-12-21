"""Page-number navigation for the marketplace grid."""

from rest_framework.pagination import PageNumberPagination


class ProductPagination(PageNumberPagination):
    """Let clients resize the grid while bounding each page and its auction query."""

    page_size = 12
    page_size_query_param = "page_size"
    max_page_size = 50
