# Product image upload

Use `upload-image` only after the user authorizes an addition to a specific
product on a specific site. It appends one image without replacing existing
images. The source must be a regular local PNG, at most 8 MiB, with dimensions
no larger than 8192 on either side and at most 16 million pixels. The target
server can impose smaller upload limits. Other input formats are not implemented.
The client checks PNG framing/checksums; PrestaShop validates and decodes the image.

```sh
python3 tools/ps_api.py upload-image --site shop-demo --credential catalog-write --id 123 --file local/assets/product-demo.png
```

An explicit positive shop_id is mandatory. Permission guidance is given only
when requested: images GET + POST and products GET. Verify actual rights and
advertised PNG support on the target installation before uploading.

The command saves the source PNG, SHA-256 plan, before/after product XML, upload
response and image listing under private ignored local/changes/. A second product
read detects changes during preparation. It then sends one multipart POST to
`/api/images/products/{product_id}` with the field `image` and verifies exactly
one new product image association, preserved existing images and other returned
product values. It also reads the product image listing to verify the image ID.
The upload response may contain the server image encoded in base64; keep it local.

PrestaShop selects the first image as cover if the product has no cover. Existing
covers remain unchanged. No image legends, combinations or replacement/deletion
are handled by this command. Server hooks can run during upload. The preparation
check is not an atomic concurrency guarantee; failures can leave an image already
created. Inspect the current product and local evidence before retrying, and never
send a second POST merely because verification failed.

Keep generated test assets and prompts under local/assets/. Clearly identify
illustrative test images when they are not official product photography.
Reads have been checked on PS 1.7.8.11, 8.2.5 and 9.0.3; image upload has been
checked on PS 8.2.5. Image writes on other versions remain unverified.

Reference: [PrestaShop image management](https://devdocs.prestashop-project.org/8/webservice/tutorials/advanced-use/image-management/).
