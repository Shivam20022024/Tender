
async function inspectGeM() {
  const url = "https://gem.gov.in/";

  try {
    const response = await fetch(url, {
      signal: AbortSignal.timeout(20000),
      headers: {
        "User-Agent": "Mozilla/5.0"
      }
    });

    const body = await response.text();

    // Store the complete response in memory
    const websiteResponse = {
      url: response.url,
      status: response.status,
      statusText: response.statusText,
      contentType: response.headers.get("content-type"),
      headers: Object.fromEntries(response.headers.entries()),
      body: body
    };

    console.log("Status:", websiteResponse.status);
    console.log("Content type:", websiteResponse.contentType);
    console.log("Body length:", websiteResponse.body.length);
    console.log("Response preview:", websiteResponse.body.slice(0, 5000));

    // Full response remains available in this variable
    return websiteResponse;

  } catch (error) {
    console.error("Could not retrieve GeM:", error.message);
    return null;
  }
}

inspectGeM().then(websiteResponse => {
  if (websiteResponse) {
    console.log("Full response captured in memory.");
  }
});
