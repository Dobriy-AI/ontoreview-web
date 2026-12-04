<?php
// Run through kubectl exec in the existing Matomo pod. No credentials leave it.
// This idempotent script changes only the OntoReview property.
define('PIWIK_DOCUMENT_ROOT', '/opt/bitnami/matomo');
define('PIWIK_INCLUDE_PATH', PIWIK_DOCUMENT_ROOT);
require_once PIWIK_DOCUMENT_ROOT . '/core/bootstrap.php';
$environment = new \Piwik\Application\Environment(null);
$environment->init();
\Piwik\Access::getInstance()->setSuperUserAccess(true);
\Piwik\Plugin\Manager::getInstance()->loadActivatedPlugins();
$api = \Piwik\Plugins\SitesManager\API::getInstance();
$urls = ['https://ontoreview.net', 'https://ontoreview.org'];
$site = null;
foreach ($api->getAllSites() as $existing) {
    if ($existing['main_url'] === $urls[0]) $site = (int)$existing['idsite'];
}
if (!$site) $site = $api->addSite(siteName: 'OntoReview', urls: $urls, ecommerce: 0, siteSearch: 0, timezone: 'Europe/Vienna', currency: 'EUR', group: 'Products', keepURLFragments: 0, excludeUnknownUrls: 1);
$api->addSiteAliasUrls($site, $urls);
$dimensions = \Piwik\Plugins\CustomDimensions\API::getInstance();
$names = ['Surface', 'Approved campaign', 'Page category', 'Deployment', 'Viewport'];
$existing = $dimensions->getConfiguredCustomDimensions($site);
foreach ($existing as $dimension) {
    $slot = (int)$dimension['idcustomdimension'];
    if ($slot <= 5 && ($dimension['name'] !== $names[$slot - 1] || $dimension['scope'] !== 'action')) {
        throw new RuntimeException("Dimension conflict on site $site slot $slot");
    }
}
foreach ($names as $name) {
    if (!in_array($name, array_column($existing, 'name'), true)) $dimensions->configureNewCustomDimension($site, $name, 'action', true);
}
$goals = \Piwik\Plugins\Goals\API::getInstance();
$existingGoals = array_column($goals->getGoals($site), 'name');
foreach (['Workspace opened' => 'workspace-ready', 'Assessment accepted' => 'assessment-queued', 'Assessment completed' => 'assessment-completed', 'Report download clicked' => 'result-download'] as $name => $action) {
    if (!in_array($name, $existingGoals, true)) $goals->addGoal($site, $name, 'event_action', $action, 'exact', true, false, false, 'Consented browser event. Assessment completion is observed from the server. Download measures a click, not a confirmed transfer.');
}
\Piwik\Tracker\Cache::deleteTrackerCache();
echo json_encode(['siteId' => $site, 'urls' => $api->getSiteUrlsFromId($site), 'dimensions' => array_column($dimensions->getConfiguredCustomDimensions($site), 'name'), 'goals' => array_column($goals->getGoals($site), 'name')], JSON_PRETTY_PRINT|JSON_UNESCAPED_SLASHES)."\n";
