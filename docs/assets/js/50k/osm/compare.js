
const settings = window.sheetCompareSettings || {};
const GRID_LAYER_INDEX = settings.gridTitle || 'SOI OSM Index Grid';

const boundaryStyle = new ol.style.Style({
    stroke: new ol.style.Stroke({
        color: 'black',
        width: 2,
    }),
    fill: new ol.style.Fill({
        color: 'rgba(255,255,255,0.0)',
    }),
});

const gridStyle = new ol.style.Style({
    stroke: new ol.style.Stroke({
        color: 'black',
        width: 1,
    }),
    fill: new ol.style.Fill({
        color: 'rgba(255,255,255,0.0)',
    }),
});

function getMap(target, view) {
    return new ol.Map({
        controls: [],
        interactions: getInteractions(false),
        target,
        view
    });
}

const soi_attribution = settings.attribution || makeLink('https://onlinemaps.surveyofindia.gov.in/FreeMapSpecification.aspx', '1:50000 Open Series Maps') +
                    ' &copy; ' +
                    makeLink('https://www.surveyofindia.gov.in/pages/copyright-policy', 'Survey Of India');
function getSOILayer() {
    const src = new ol.source.XYZ({
        url: settings.tileUrl || 'https://indianopenmaps.com/soi/osm/{z}/{x}/{y}.webp',
        maxZoom: settings.nativeMaxZoom ?? 42,
        attributions: [soi_attribution],
    });
    return new ol.layer.Tile({
        background: 'grey',
        source: src,
        maxZoom: 14,
    });
}

function getGridSource() {
    const src = new ol.source.Vector({
        format: new ol.format.GeoJSON(),
        url: settings.gridUrl || '/india_topo_maps/50k/osm/osm_index.geojson',
        overlaps: settings.overlappingSheets ?? false,
        attributions: [
            settings.gridAttribution || makeLink("https://onlinemaps.surveyofindia.gov.in/FreeOtherMaps.aspx", "SOI OSM Index(simplified)")
        ]
    });
    return src;
}


function getLayer(src, style, visible) {
    const layer = new ol.layer.Vector({
        visible: visible,
        source: src,
        style: gridStyle
    });
    return layer;
}


function getLayerGroup() {

    const { IndiaBoundaryCorrectedTileLayer } = IndiaBoundaryCorrector;

    const osmLayer = new IndiaBoundaryCorrectedTileLayer({
        url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
        sourceOptions: {
            attributions: [
                '&copy; ' + makeLink('https://www.openstreetmap.org/copyright', 'OpenStreetMap contributors') 
            ],
        },
        baseLayer: true,
        visible: true,
        maxZoom: 19,
        title: 'OpenStreetMap',
    });
    const gStreetsLayer = new ol.layer.Tile({
        source: new ol.source.XYZ({
            url: 'https://mt{0-3}.google.com/vt/lyrs=m&x={x}&y={y}&z={z}',
            attributions: [
                'Map data &copy; 2023 Google'
            ]
        }),
        baseLayer: true,
        visible: false,
        maxZoom: 20,
        title: 'Google Streets',
    });
    const gHybridLayer = new ol.layer.Tile({
        source: new ol.source.XYZ({
            url: 'https://mt{0-3}.google.com/vt/lyrs=s,h&x={x}&y={y}&z={z}',
            attributions: [
                'Map data &copy; 2023 Google',
                'Imagery &copy; 2023 TerraMetrics'
            ]
        }),
        baseLayer: true,
        visible: false,
        maxZoom: 20,
        title: 'Google Hybrid',
    });
    const esriWorldLayer = new ol.layer.Tile({
        source: new ol.source.XYZ({
            url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
            attributions: [
                'Tiles &copy; Esri',
                'Source: Esri, i-cubed, USDA, USGS, AEX, GeoEye, ' +
                'Getmapping, Aerogrid, IGN, IGP, UPR-EGP, and the GIS User Community'
            ]
        }),
        baseLayer: true,
        visible: false,
        maxZoom: 20,
        title: 'ESRI Satellite',
    });
    const otmLayer = new IndiaBoundaryCorrectedTileLayer({
        url: 'https://tile.opentopomap.org/{z}/{x}/{y}.png',
        layerConfig: 'open-topo',
        sourceOptions: {
            attributions: [
                'Map data: &copy; ' + makeLink('https://www.openstreetmap.org/copyright', 'OpenStreetMap contributors'),
                makeLink('http://viewfinderpanoramas.org', 'SRTM'),
                'Map style: &copy; ' +
                makeLink('https://opentopomap.org', 'OpenTopoMap') +
                ' (' + makeLink('https://creativecommons.org/licenses/by-sa/3.0/', 'CC-BY-SA') + ')'
            ]
        },
        baseLayer: true,
        visible: false,
        maxZoom: 17,
        title: 'OpenTopoMap'
    });

    return new ol.layer.Group({
        title: 'Base Layers',
        openInLayerSwitcher: true,
        layers: [
            gHybridLayer,
            gStreetsLayer,
            esriWorldLayer,
            otmLayer,
            osmLayer,
        ]
    });
}

document.addEventListener("DOMContentLoaded", () => {

    var statusElem = document.getElementById('call_status');
    var setStatus = (msg, err) => {
        var alreadyError = false;
        const prevMsg = statusElem.innerHTML;
        if (statusElem.hasAttribute("class")) {
            alreadyError = true;
        }
        if (err === true) {
            if (alreadyError === true) {
                msg = prevMsg + '<br>' + msg;
            } else {
                statusElem.setAttribute("class", "error");
            }
            statusElem.innerHTML = msg;
        } else if (alreadyError !== true) {
            statusElem.removeAttribute("class");
            statusElem.innerHTML = msg;
        }
    };

    ol.proj.useGeographic();

    const view = new ol.View({
        zoom: settings.zoom ?? 0,
        maxZoom: settings.nativeMaxZoom ?? 14,
        center: settings.center || [0, 0]
    });
    var map1 = getMap('map1', view);
    var map2 = getMap('map2', view);

    const soiLayer = getSOILayer();
    map1.addLayer(soiLayer);
    map2.addLayer(new ol.layer.Vector({
        source: new ol.source.Vector({
            attributions: [soi_attribution]
        })}
    ));
    const layerGroup = getLayerGroup();
    map2.addLayer(layerGroup);

    var compareElem = document.getElementById('compare');

    const gridSrc = getGridSource();
    gridSrc.on('featuresloaderror', () => setStatus('The sheet footprints could not be loaded.', true));
    var getGridLayer = () => {
        return new ol.layer.Vector({
            title: GRID_LAYER_INDEX,
            visible: false,
            source: gridSrc,
            style: gridStyle,
            displayInLayerSwitcher: true
        });
    };
    const gridLayer1 = getGridLayer();
    const gridLayer2 = getGridLayer();
    map1.addLayer(gridLayer1);
    map2.addLayer(gridLayer2);

    const popup = new ol.Overlay.Popup({
        popupClass: 'default',
        closeBox: true,
        positioning: 'center-left',
        autoPan: { animation: { duration: 250 } }
    });
    map2.addOverlay(popup);
    gridLayer2.on('change:visible', () => {
        const visible = gridLayer2.getVisible();
        gridLayer1.setVisible(visible);
        if (!visible) popup.hide();
    });

    // Older links stored two visibility flags from the mosaic map.
    const flags = new URLSearchParams(window.location.search).get('l');
    if (/^[01]{2}$/.test(flags)) {
        soiLayer.setVisible(flags[0] === '1');
        gridLayer2.setVisible(flags[1] === '1');
    }
    // All layers must exist before Link restores the view and visibility flags.
    map2.addInteraction(new ol.interaction.Link());

    // The swipe clips the layer canvases. The top map receives clicks on both sides.
    map2.on('click', event => {
        if (!gridLayer2.getVisible()) return;
        const features = map2.getFeaturesAtPixel(event.pixel, {
            layerFilter: layer => layer === gridLayer2
        });
        if (features.length && settings.sheetPopup) {
            popup.show(event.coordinate, settings.sheetPopup(features));
            return;
        }
        const id = features[0]?.get('id') ?? features[0]?.getId();
        if (id == null) {
            popup.hide();
            return;
        }
        const label = document.createElement('b');
        label.textContent = String(id).replace(/_/g, '/');
        popup.show(event.coordinate, label);
    });

    var swipe = new ol.control.SwipeMap({ right: true });

    function tickleSwipe() {
      const pos = swipe.get('position');
      console.log('tickle', pos);
      swipe.set('position', pos - 0.000001);
    }
    map2.on('change:size', function(e) {
        // hack to trigger redraw on fullscreen and inital render
        console.log('change event fired:', e);
        tickleSwipe();
    });


    map1.addInteraction(new ol.interaction.Synchronize({ maps: [map2] }));
    map2.addInteraction(new ol.interaction.Synchronize({ maps: [map1] }));
    var layerSwitcher = new ol.control.LayerSwitcher({
        reordering: false,
        noScroll: true,
        mouseover: true,
    });
    map2.addControl(layerSwitcher);

    map2.addControl(new ol.control.FullScreen({ source: 'compare' }));
    map2.addControl(new ol.control.Zoom());
    map2.addControl(new ol.control.Attribution({ collapsed: true, collapsible: true }));
    // map1.addControl(new ol.control.Attribution({ collapsed: true, collapsible: true}));
    var currentMode;
    function setMode(mode) {
        if (mode) {
            currentMode = mode;
            // Remove tools
            map2.removeControl(swipe);
            // Set interactions
            switch (mode) {
                case 'swipev':
                case 'swipeh': {
                    map2.addControl(swipe);
                    swipe.set('orientation', (mode==='swipev' ? 'vertical' : 'horizontal'));
                    break;
                }
            }
            // Update position
            document.getElementById("compare").className = mode;
        }
        map1.updateSize();
        map2.updateSize();
    }
    setMode('swipev');
});
