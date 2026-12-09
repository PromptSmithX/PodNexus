from app.crawlers.sources.pawfecthouse.product import gallery


async def test_product_gallery_only_ordered_lazy_srcset_dedup(adapter):
    product = await adapter.extract_product(
        "https://pawfecthouse.com/products/family-with-pets-2026"
    )
    assert [image.source_url for image in product.images] == [
        "https://pawfecthouse.com/cdn/acrylic-hero.jpg?width=800",
        "https://pawfecthouse.com/cdn/acrylic-back.jpg?width=400",
        "https://pawfecthouse.com/cdn/acrylic-detail.jpg?width=600",
    ]
    assert [image.position for image in product.images] == [1, 2, 3]
    assert [image.image_role for image in product.images] == ["hero", "unknown", "unknown"]
    assert all(
        image.download_status == "metadata_only" and image.storage_key is None
        for image in product.images
    )
    assert product.images[0].width == product.images[0].height == 800
    assert product.images[0].alt_text == "Family front"


def test_no_media_root_does_not_use_og_or_banner(document):
    assert (
        gallery(
            document(
                '<meta property="og:image" content="/banner.jpg"><main data-product-root><img src="/recommend.jpg"></main>'
            )
        )
        == []
    )


def test_unsafe_src_and_blank_srcset_are_skipped(document):
    doc = document(
        '<main data-product-root><div data-product-media><img src="data:image/gif;base64,abc"><img srcset=" "><img srcset=", "><img src="javascript:void(0)"></div></main>'
    )
    assert gallery(doc) == []
