"""Source-authored GraphHopper specifications; no model API is used."""
import copy
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
INPUT = ROOT / 'dataset/lloc50_cross_language/java/graphhopper.json'
OUT = ROOT / 'dataset/lloc50_cross_language/graphhopper_adverbug_20261215'
SECTIONS = ('Functional Description', 'Args', 'Returns', 'Preconditions',
            'Postconditions', 'Invariants', 'Exception')
SPECS = {}


def spec(index, description, args, returns, post, *, pre='None', invariant='None', exception='None'):
    def render(value):
        return '\n'.join('- ' + item for item in value) if isinstance(value, list) else value
    values = (description, args, returns, pre, post, invariant, exception)
    SPECS[index] = '\n'.join(f'{name}:\n{render(value)}' for name, value in zip(SECTIONS, values))


for index, edge_based in ((0, True), (3, False)):
    spec(index,
         'Runs an initial bidirectional contraction-hierarchy search, then ranks candidate via nodes and '
         'reroutes candidate paths through them. The best found path is added first; further paths must pass '
         'detour-distance, shared-distance and local optimality tests.',
         ['s (int): Source node passed to the initial search and each source-to-via search; other constraints UNSPECIFIED.',
          't (int): Target node passed to the initial search and each via-to-target search; other constraints UNSPECIFIED.'],
         ['List<AlternativeInfo>: Collections.emptyList() if the initial extracted path is not found.',
          'Otherwise returns the instance alternatives list, including the initial path with share zero and accepted alternatives in candidate-processing order.'],
         ['Calls the inherited single-use check before initializing or running the search; the check sets alreadyRun on its first successful call.',
          ('Matches forward entries against backward entries indexed by adjacent node. Candidate weight is '
           '0.2 times the two visited-path weights plus preliminary share; candidates above the initial weight '
           'factor or preliminary share threshold are skipped.' if edge_based else
           'Matches forward and backward entries by traversal key. Candidate weight is 0.2 times the two '
           'visited-path weights plus preliminary share; candidates above the initial weight factor or preliminary share threshold are skipped.'),
          'Processes candidates in ascending candidate weight; rejects detourLength > directLength * maxWeightFactor, share > maxShareFactor, and a false tTest result.',
          'The share helper counts a candidate edge when both endpoint nodes belong to the union of accepted-alternative nodes, then divides that distance sum by candidate distance. Shared distance with the initial path similarly uses its node membership, not exact shared edge identity.',
          ('Routes source to via with the incoming edge constraint, then the preceding node to target using '
           'that edge. A missing second path is skipped before concatenation; source-router visited nodes '
           'are added immediately, but second-router visited nodes are added only after this guard.' if edge_based else
           'Routes source to via and via to target with DijkstraBidirectionCH and the configured extractor; '
           'concatenates them and adds both routers\' visited counts to extraVisitedNodes.'),
          'Checks alternatives.size() >= maxPaths only after appending an accepted alternative, then breaks. This is a stopping threshold, not an upfront cap that suppresses the initial path or candidate iteration.'],
         exception=['IllegalStateException: The inherited checkAlreadyRun finds alreadyRun true, before search initialization.'])

spec(1,
     'Configures the supplied Dropwizard environment with GraphHopper lifecycle management, Jersey '
     'bindings, route resources and health checks. Transit resources depend on the gtfs.file setting, '
     'while realtime-feed bindings independently depend on whether configured realtime feeds are empty.',
     ['configuration (GraphHopperBundleConfiguration): Supplies GraphHopper settings and realtime-feed/client settings; nullability and other constraints UNSPECIFIED.',
      'environment (Environment): Receives lifecycle-managed objects, Jersey registrations and health-check registration; other constraints UNSPECIFIED.'],
     'None - The function does not return a value.',
     ['Before registrations, rejects any String system-property key starting with graphhopper.; the supported alternative is conveyed in the exception message as dw.graphhopper.',
      'Registers the violation mapper, GPX filter, MultiException mappers/writer, a managed GraphHopper instance, and bindings for configuration, graph, triangulation and the listed routing factories.',
      'Always registers MVT, nearest, route, isochrone, map-matching, SPT, i18n, info and health resources, and registers a graphhopper health check.',
      'When gtfs.file is present, registers PT resources/redirect filter and a PtRouter binding: free_walk takes precedence over trip_based, otherwise classic; also registers all three named variants.',
      'For empty realtime feeds binds EmptyRealtimeFeedFactory as a singleton. Otherwise creates the named HTTP client, creates and lifecycle-manages RealtimeFeedLoadingCache, and binds its factory and client.'],
     pre=['System properties must have no String key starting with graphhopper.; this is checked before any environment registration.'],
     exception=['IllegalArgumentException: A String system-property key starts with graphhopper., before all environment changes.'])

spec(2,
     'Builds a translated instruction description from the instruction sign, street name and extra '
     'information. A raw-name instruction returns immediately; otherwise ferry-exit decoration takes '
     'precedence over destination decoration.',
     ['tr (Translation): Provides translated text and argument interpolation when rawName is false; it is not accessed on the raw-name return path. Other constraints UNSPECIFIED.'],
     ['String: getName() directly when rawName is true.',
      'Otherwise the sign-specific translation, optionally wrapped by leave_ferry or by the destination/ref translations.'],
     ['For CONTINUE_ON_STREET uses continue or continue_onto according to the normalized street name. FERRY uses the extraInfo ferry key as a translation key; PT start, transfer and end use their respective keys.',
      'U-turn signs share u_turn; keep, sharp, ordinary and slight turn signs select direction keys. Unknown signs use unknown with the numeric sign. Known directions use turn_onto only for a nonempty street name.',
      'When ferry information equals leave_ferry, returns its wrapping translation before examining destination fields. Otherwise chooses toward_destination_with_ref, toward_destination or toward_destination_ref_only by non-null destination/ref presence.'],
     exception=['RuntimeException: rawName is false, the sign is FERRY, and extraInfo has no ferry value.'])

spec(4,
     'Creates path-detail builders using fixed built-in categories, conditional-key requests and '
     'encoded-value types. It validates the final builder count against the request count and returns '
     'the builders in construction order rather than request order.',
     ['requestedPathDetails (List<String>): Requested names; duplicates affect the final count check and conditional/encoded-value loops. Other constraints UNSPECIFIED.',
      'path (Path): Supplies constant leg time, distance and weight when requested; other constraints UNSPECIFIED.',
      'evl (EncodedValueLookup): Resolves orientation and requested encoded values; other constraints UNSPECIFIED.',
      'weighting (Weighting): Passed to average-speed, time, weight and intersection builders; other constraints UNSPECIFIED.',
      'graph (Graph): Passed to the intersection builder; other constraints UNSPECIFIED.'],
     'List<PathDetailsBuilder>: All constructed builders if their count exactly equals requestedPathDetails.size().',
     ['Adds constant leg and change-angle builders first, then one KVStringDetails for every request ending in _conditional, then the fixed name/ref/destination and speed/edge/time/weight/distance/intersection categories.',
      'For every requested name known to evl, adds a Decimal, Boolean, Enum, String or Int builder according to its encoded-value type, even if another category already added a builder for that name.',
      'When too few builders exist, removes each built name once from a cloned request list to construct the missing-details error. An equal count is the actual acceptance check.'],
     exception=['IllegalArgumentException: A requested encoded value exists but is none of the five handled types; this occurs before final count validation.',
                'IllegalArgumentException: After construction requestedPathDetails.size() exceeds builders.size().',
                'IllegalStateException: After construction builders.size() exceeds requestedPathDetails.size().'])

spec(5,
     'Resolves a routing profile, snaps a point, and creates a shortest-path-tree-based isochrone '
     'response using a triangulator and contour builder. Positive weight limits take precedence over '
     'positive distance limits, otherwise a time limit is used.',
     ['uriInfo (UriInfo): Supplies query parameters for hints; other constraints UNSPECIFIED.',
      'profileName (String): Initial profile hint, replaced by the resolver result; other constraints UNSPECIFIED.',
      'nBuckets (OptionalInt): Required when bucket levels are constructed; its value controls the loop count and level spacing. No numeric range is enforced by this method body.',
      'reverseFlow (boolean): Passed to ShortestPathTree to choose traversal direction.',
      'point (GHPointParam): Supplies latitude/longitude for snapping and choosing a contour component; other constraints UNSPECIFIED.',
      'timeLimitInSeconds (OptionalLong): Consulted only when weight and distance limits are nonpositive; converted to milliseconds.',
      'distanceLimitInMeter (OptionalLong): Consulted only when the weight limit is nonpositive; a positive value selects distance.',
      'weightLimit (OptionalLong): Consulted first after valid profile/snap setup; a positive value selects weight.',
      'respType (ResponseType): geojson selects FeatureCollection output; every other value takes the polygons/info branch.',
      'toleranceInMeter (double): Converted to degrees and passed to triangulate.',
      'fullGeometry (boolean): Keeps complete MultiPolygons when true; otherwise selects a main component and retains its exterior ring only.'],
     'Response: HTTP OK JSON entity with X-GH-Took set from elapsed seconds multiplied by 1000.',
     ['Builds hints with CH and LM disabled; resolves the profile using a copy, then removes legacy routing parameters from working hints.',
      'Uses edge-based traversal exactly for a profile with turn costs. Search limits include extra margins: max(14% of limit, 2000) for weight/distance and max(14%, 200000 milliseconds) for time.',
      'Uses bucket levels (i+1)*limit/buckets. Each feature has a zero-based bucket property; geojson features also have copyrights.',
      'geojson returns type FeatureCollection and features. Other response types return polygons and info with copyrights, rounded took milliseconds, and nonempty road_data_timestamp; logs contour levels and visited-node timing.'],
     exception=['IllegalArgumentException: The resolved profile is absent; or, after profile/weighting setup, the snap is invalid.',
                'IllegalArgumentException: After valid profile and snap setup weightLimit is empty; distanceLimitInMeter is empty when weightLimit is present and nonpositive; or timeLimitInSeconds is empty when both preceding limits are present and nonpositive.',
                'IllegalArgumentException: nBuckets is empty when bucket levels are constructed after successful limit selection.'])

spec(6,
     'Adds an edge to the transit graph and serializes its attribute header and type-dependent payload '
     'into attribute storage at currentPointer. Edge creation and header writes precede validation of '
     'whether the edge type is supported by the switch.',
     ['src (int): Source node passed to addEdge.', 'dest (int): Destination node passed to addEdge.',
      'attrs (PtEdgeAttributes): Supplies type, time and the fields selected by that type; nullability and other constraints UNSPECIFIED.'],
     'int: The edge identifier returned by addEdge for the new edge.',
     ['Ensures attribute capacity for currentPointer+10000, calls addEdge using the original pointer, writes type ordinal and time, and advances the pointer by eight bytes for this header.',
      'ENTER_PT and TRANSFER append route_type and shared platform-descriptor ID; EXIT_PT appends platform ID; ENTER_TIME_EXPANDED_NETWORK and LEAVE_TIME_EXPANDED_NETWORK append shared feed/timezone ID.',
      'BOARD appends stop_sequence, shared trip ID, shared validity ID and transfers. ALIGHT appends the first three; HOP appends stop_sequence. WAIT, WAIT_ARRIVAL, OVERNIGHT and DWELL have no payload. Each appended integer advances the pointer by four bytes.',
      'The provided addEdge increments edgeCount, ensures node/edge capacity and prepends outgoing adjacency; incoming adjacency is updated when src differs from dest.'],
     exception=['IllegalStateException: The delegated addEdge sees edgeCount == Integer.MAX_VALUE, after attribute-capacity reservation but before writing the header.',
                'RuntimeException: The switch reaches an unsupported attrs.type; the graph edge and eight-byte header have already been written and are not rolled back.'])

spec(7,
     'Combines walking and transit legs into a ResponsePath with instructions, geometry, path details '
     'and aggregate journey information. For multiple legs, replaces leading/trailing walk legs with '
     'time-shifted copies while retaining their original durations.',
     ['gtfsStorage (GtfsStorage): Used by getCheapestFare for the resulting legs; other constraints UNSPECIFIED.',
      'tr (Translation): Associated with the generated instruction list; other constraints UNSPECIFIED.',
      'waypoints (PointList): Assigned as the response waypoints; other constraints UNSPECIFIED.',
      'legs (List<Trip.Leg>): Supplies the journey and is modified at index zero/last for qualifying walk legs. Other constraints UNSPECIFIED.'],
     'ResponsePath: Holds the resulting legs, waypoints, generated points/instructions/details, summed distance, first-departure-to-last-arrival duration, computed change count and optional cheapest fare.',
     ['For more than one leg, a leading walk ends at the next departure and a trailing walk starts at the preceding arrival, with each walk duration preserved; the passed list is changed using set.',
      'For a walking leg, appends instruction points and instructions, omitting its last instruction unless it is the final journey leg, and shifts/merges detail indices by the accumulated point count.',
      'For a transit leg not continuing in the same vehicle, creates a PT_START_TRIP instruction with distance/travel time; continuation reuses the points of the second-last instruction. Adds the first stop explicitly and again through the loop over all stops except the last, then creates/replaces the PT_END_TRIP instruction.',
      'Sets distance to the sum over all legs and time to the last arrival minus first departure. numChanges is the count of non-continuing transit legs minus one, including -1 when there are none. Sets fare only if getCheapestFare returns a value.'])

spec(8,
     'Searches finite-weight bridge paths that enter the specified center node and then leave it '
     'for a neighbor. It records the best resulting cost for each reachable original outgoing edge '
     'of that neighbor without expanding paths further beyond the neighbor.',
     ['startInEdgeKey (int): Keys the zero-cost start entry and supplies its incoming/first edge context.',
      'startNode (int): Adjacent node of the initial queued entry.',
      'centerNode (int): Controls which arriving paths are expanded and which departing paths produce results.'],
     'IntObjectMap<BridePathEntry>: A new map keyed by original outgoing edge key, with the least encountered finite total weight and the associated parent-linked CH path entry.',
     ['Clears the instance queue and map, initializes a zero-weight entry, and runs until the queue is empty.',
      'When an outgoing edge reaches centerNode, combines accumulated, turn and edge weight and inserts/updates its last-original-edge-key entry only on a strictly better weight; infinite weights are skipped.',
      'Otherwise, only when the current entry is at centerNode, combines the departing edge cost with each original onward turn cost and inserts/updates the result keyed by that original edge. Infinite intermediate/total weights are skipped.',
      'Updates path-entry edge IDs, weights, original-edge counts and parent links on improvements. The current incoming-edge key is also updated for result-path improvements.'])

spec(9,
     'Combines scheduled stop times and realtime trip updates into a TripWithStopTimes using the '
     'first agency timezone. Delay propagates between supplied updates, and scheduled arrivals and '
     'departures are clamped against the previously emitted time.',
     ['feed (GTFSFeed): Supplies first-agency timezone, original trip, keyed scheduled stop times and interpolated stop sequences; other constraints UNSPECIFIED.',
      'tripUpdate (GtfsRealtime.TripUpdate): Supplies trip IDs, schedule relationship and stop-time updates, processed in their supplied order; other constraints UNSPECIFIED.'],
     'GtfsReader.TripWithStopTimes: A newly assembled trip with the output stop times, an empty validity BitSet, and arrival/departure cancellation sets.',
     ['Copies only trip_id and route_id from an existing trip, otherwise takes them from the update. Appends a NO_DATA sentinel after the greater of the last update sequence and maximum interpolated sequence so intervening scheduled stops are emitted.',
      'While filling gaps between updates, missing scheduled sequence numbers are skipped. Existing scheduled entries are cloned, delayed and clamped in arrival-then-departure order. For an update with an existing scheduled stop, NO_DATA resets delay to zero before optional arrival/departure delay fields override it; SKIPPED records the sequence in both cancellation sets without removing the stop.',
      'For a missing scheduled stop, NO_DATA is ignored. Otherwise only an ADDED trip creates a new stop. In that branch BOTH arrival_time and departure_time are calculated from stopTimeUpdate.getArrival().getTime() as seconds since local-day truncation; it does not use the departure event or apply the scheduled-entry clamping logic.'],
     exception=['RuntimeException wrapping GTFSFeed.FirstAndLastStopsDoNotHaveTimes: The interpolated-stop-time lookup throws this exception, after timezone/trip setup and before update iteration.',
                'RuntimeException: During iteration a stop has no original scheduled entry, its relationship is not NO_DATA, and the trip relationship is not ADDED.'])

spec(10,
     'Proposes replacement elevations for nodes touching bridge, tunnel or ferry edges using '
     'nearby road samples. Rejects proposals through repeated slope-guard passes, then writes '
     'accepted tower elevations and reinterpolates affected non-structure edges.',
     'None', 'None - The function does not return a value.',
     ['Marks nodes incident to structure edges and separately those incident to non-structure edges. Collects samples over non-structure routes using the supplied 50-meter-limited Dijkstra helper, including usable cutoff samples on overshooting edges.',
      'For each candidate uses inverse-square distance weights with distance floored at 1.0. No samples or an elevation difference not greater than 1e-6 clears its changed-node bit; writes are staged until all proposals exist.',
      'Repeatedly removes all proposals rejected against the current full proposal set until no rejection occurs. The guard skips zero-length edges and neighbors without ground-touching edges; it rejects overall slope maximum increases above 1e-9 or a structure maximum exceeding max(old structure maximum, 0.015) + 1e-9. This is not an unrestricted guarantee about every edge slope.',
      'Writes surviving elevations with each node\'s existing latitude/longitude. Only non-structure edges with a changed endpoint are passed to reinterpolatePillars; the helper rewrites internal pillar elevations and recomputes edge distance even when there are no pillars. Logs correction, skip/rejection counts and timings.'])

spec(11,
     'Runs or resumes an instance-cached one-to-many Dijkstra search for a target node, reusing '
     'weights, parents and the heap when doClear is false. Several cached/initial target returns '
     'occur before the main expansion loop and its limit checks.',
     ['from (int): Initializes currNode only on the doClear branch; otherwise existing search state is reused.',
      'to (int): Saved as this.to after the small-weights-array guard and used for cache checks and target completion.'],
     ['int NOT_FOUND: weights.length < 2; an exhausted or limited reused search; or exhaustion/visited/weight/time limit after expansion.',
      'Otherwise the target node: directly to on the cache-hit branch, or currNode when finished() (currNode == to) holds.'],
     ['On doClear, resets only recorded changed nodes, clears heap/change tracking, sets currNode from the argument, and initializes zero source weight only for node-based traversal.',
      'On reuse, immediately returns to if it has a parent and weight no greater than weights[currNode]. Otherwise checks heap/visited/time limits before polling another node. These returns do not reset visitedNodes.',
      'After these setup branches resets visitedNodes to zero and tests target completion before expanding. An immediate finish with an empty heap sets doClear true.',
      'Each expansion increments visitedNodes, filters edges, skips infinite candidate weight and inserts or strictly improves weights/parents/edge IDs. It then checks heap emptiness and visited/weight/time limits before peeking at the next node and testing the target; peeking preserves the node for later cached queries.'])

spec(12,
     'Adds or overwrites weighted bicycle-priority entries based on road tags and bike designation. '
     'The rule blocks execute in order, so later writes at the same numeric map key can override '
     'earlier preferences; the final bicycle-class adjustment takes the better key-100 priority.',
     ['way (ReaderWay): Supplies highway, speed, surface, cycleway, sidepath, pedestrian, railway and class tags; other constraints UNSPECIFIED.',
      'bikeDesignated (boolean): Enables designated-route priorities and changes pushing-section treatment.',
      'weightToPrioMap (TreeMap<Double, PriorityCode>): Mutated at keys 40, 50 and 100. Its highest-key existing priority is consulted in the lane/shared-cycleway branch; other constraints UNSPECIFIED.'],
     'None - The function does not return a value.',
     ['Bike designation sets key 100 to VERY_NICE for a path or a good-surface track, otherwise PREFER. Cycleways then set key 100 according to foot/segregation; preferred/slow highways use key 40, and avoided/high-speed roads use key 50 with tunnel worsening. The parsed max-speed value is used as implemented, including its missing-value comparisons.',
      'use_sidepath sets key 100 to REACH_DESTINATION; optional_sidepath sets AVOID. A cycleway track subsequently sets VERY_NICE; lane/opposite_track/shared_lane/share_busway/shoulder uses current.better(), the next higher configured priority, only when the current highest-key priority is below PREFER.',
      'Only when those cycleway branches do not apply, pushing sections/parking aisles set key 100 from steps, bicycle access, designation and unsegregated foot use. Tram sets key 50 to AVOID_MORE.',
      'Uses the configured classBicycleKey, falling back to class:bicycle only if absent, and compute(100) retains the higher of the existing and converted class priority.'])

spec(13,
     'Copies present weight, time and distance matrices from JSON into MatrixResponse rows and '
     'optionally imports problem hints. Array-size validation is delegated to checkArraySizes, '
     'whose checks occur inside its varargs loop rather than unconditionally.',
     ['matrixResponse (MatrixResponse): Receives enabled matrix rows and optional disconnected/invalid-point information; receiver dimensions control row-setter validation.',
      'solution (JsonNode): Provides optional weights, times, distances and hints; other constraints UNSPECIFIED.',
      'failFast (boolean): When false, null cells become maximum-value sentinels and hints are imported; when true, null cells pass through the normal JsonNode numeric conversions instead.'],
     'None - The function does not return a value.',
     ['Traverses weights, then times, then distances for shape setup and each row; stores weight/time/distance rows in that order. Time numeric values use asLong()*1000; distances use Math.round(asDouble()) narrowed to int.',
      'With failFast false, null weights/times/distances become Double.MAX_VALUE, Long.MAX_VALUE and Integer.MAX_VALUE respectively. With no matrices, no rows are written, but eligible hints are still processed.',
      'The first weights check has zero varargs, so it does not reject an empty weights-only array or row. Times checks have a weights vararg even when null; distances checks have two varargs, so zero lengths are rejected there. Non-null companion arrays must have matching lengths at that outer/row level.',
      'Only when failFast is false and hints exists, imports point_pairs, and imports both invalid-from and invalid-to lists when invalid_from_points exists. Repeated matching hints replace the relevant problem list through setters.'],
     exception=['IllegalArgumentException: A reached checkArraySizes call has at least one vararg and len <= 0, or a non-null companion has a different size; earlier rows may already be stored.',
                'UnsupportedOperationException: A reached MatrixResponse row setter has no storage rows for that requested output.',
                'IllegalArgumentException: After shape checks and cell conversion, a reached enabled MatrixResponse row setter receives a row width different from its configured toCount.',
                'IllegalArgumentException: After successful matrix copying, failFast is false, hints contains point_pairs, and one pair has a size other than two.'])

spec(14,
     'Decodes integer vector-tile geometry commands using accumulated zig-zag-decoded coordinate '
     'deltas and the supplied scale. Assembles points, line strings or polygon rings and falls back '
     'to an empty geometry collection when no geometry is assembled.',
     ['gf (GeometryFactory): Creates all returned geometry objects; other constraints UNSPECIFIED.',
      'geomType (GeomType): Chooses POINT, LINESTRING, POLYGON or the empty fallback; it also controls ClosePath handling.',
      'commands (List<Integer>): Encoded command/count words and coordinate delta pairs; structural validity constraints are not explicitly validated by this method.',
      'scale (double): Divides accumulated integer x and y coordinates; no nonzero/positive validation is performed.'],
     'Geometry: A single matching geometry, a multi-geometry for multiple components, or an empty GeometryCollection when no component is produced or the type is UNKNOWN/unhandled.',
     ['Each repeated MoveTo starts a new coordinate part. ClosePath consumes a repetition without reading coordinate deltas and appends a copy of the first coordinate for non-point, nonempty parts. Other positive-count commands consume a delta pair; x/y are not reset across parts.',
      'Line parts with at most one coordinate are discarded. Points flatten all parts. Polygon processing skips zero signed-area rings, uses the first nonzero ring\'s winding as shell orientation, starts a new polygon on each ring with that orientation and treats intervening opposite-orientation rings as holes.',
      'No extra geometry repair or malformed-command validation is performed in the target.'])

spec(15,
     'Prepares a shortest-path-tree search and returns a streaming CSV response. Profile/snap/limit '
     'setup occurs before return, while the search and CSV writing execute later through the '
     'StreamingOutput callback.',
     ['uriInfo (UriInfo): Supplies query hints and later logging parameters; other constraints UNSPECIFIED.',
      'profileName (String): Initial profile hint replaced by the resolver result; other constraints UNSPECIFIED.',
      'reverseFlow (boolean): Selects reverse search and reverse encoded edge-value access in CSV rows.',
      'point (GHPointParam): Supplies the snapping coordinate; other constraints UNSPECIFIED.',
      'columnsParam (String): Nonempty text is split on commas without trimming; null/empty selects longitude,latitude,time,distance.',
      'timeLimitInSeconds (OptionalLong): Required only when the distance limit is present and nonpositive; converted to milliseconds.',
      'distanceInMeter (OptionalLong): Must be present when evaluated; a positive value selects distance instead of time.'],
     'Response: HTTP OK with text/csv media type and a StreamingOutput entity; returning it does not itself run the tree search.',
     ['Disables CH/LM hints, resolves the profile, removes legacy hints, snaps the point and selects edge-based traversal for profiles with turn costs. Unlike the isochrone endpoint, does not add a margin to its search limit.',
      'The callback writes requested column names as a header, then one row per search label. Built-ins expose node/edge IDs, distance/time and current/previous coordinates; previous time/distance default to zero and previous coordinates render null when absent. Coordinates are rounded to six decimals.',
      'For non-built-in columns, invalid/missing incoming edges yield an empty value. street_name removes commas. Supported encoded values are Decimal, Enum, Boolean and Int, using reverse values exactly when reverseFlow is true; arbitrary strings are not automatically supported.',
      'The writer is closed by try-with-resources; search timing and visited nodes are logged after streaming search completes.'],
     exception=['IllegalArgumentException: The resolved profile is missing, or the subsequent snap is invalid.',
                'IllegalArgumentException: After valid profile/snap setup distanceInMeter is empty; or it is nonpositive and timeLimitInSeconds is empty. After limit selection, a split producing no columns is rejected.',
                'During streaming, IllegalArgumentException: A non-built-in, non-street_name column is reached on a valid existing edge but its encoded value is not a handled type.',
                'During streaming, RuntimeException wrapping IOException: Writing the header/rows or closing the writer throws IOException; row-write IOException is wrapped inside the search callback.'])

spec(16,
     'Submits an asynchronous matrix request and polls its job until a finished/error response, '
     'an unsupported status, or the iteration limit. A response-level message can return a '
     'MatrixResponse containing errors before any polling.',
     ['ghRequest (GHMRequest): Supplies request JSON inputs, output arrays, optional point/from/to lists, hints, service URL/key and failFast behavior; other constraints UNSPECIFIED.'],
     'MatrixResponse: Sized from points when present, otherwise separate from/to lists, with output storage enabled by requested times/distances/weights. Contains copied response headers/status, matrix rows or reported errors according to the executed branch.',
     ['Creates the POST body and MatrixResponse before the try block. Posts to /calculate, stores its headers, and returns immediately with parsed errors/status if the POST JSON contains message; otherwise requires job_id.',
      'Each iteration optionally sleeps BEFORE requesting /solution/id. Retries one GET exactly once only when the first GET throws SocketTimeoutException. Stores each polling status code and parsed errors, breaking on errors.',
      'waiting/processing continue polling. finished checks usable output entities and fills matrices only without errors, then breaks. An unsupported status is added as a RuntimeException error object rather than thrown.',
      'Checks iteration exhaustion after the loop, including zero/nonpositive maxIterations. Debug hints enable request/response logging.'],
     exception=['IllegalStateException: The POST JSON has no message and no job_id after successful POST/parsing.',
                'IllegalStateException: The loop ends with i >= maxIterations; earlier message/error/finished breaks avoid this only when their loop index is below the limit.',
                'RuntimeException wrapping InterruptedException or IOException: A reached operation inside the try block throws either; a first polling SocketTimeoutException is retried, while the retry\'s IOException reaches this wrapper. Operations before the try are outside this catch.'])

spec(17,
     'Creates instance transit-storage/index objects and either loads an existing transit graph '
     'or constructs one from configured GTFS feeds. Trip-based transfers are loaded or computed '
     'for each configured schedule day when that mode is enabled.',
     'None', 'None - The function does not return a value.',
     ['Replaces ptGraph and gtfsStorage, links them and creates a global-bounds stop index before testing loadExisting.',
      'On existing storage, calls loadExisting on ptGraph and stopIndex without testing those return values. In trip-based mode loads each schedule-day transfer map and initializes pattern-boardings access for every feed stop.',
      'For new storage, checks write access, creates storage/graph/index structures, loads comma-separated gtfs.file entries as gtfs_0, gtfs_1, etc., post-initializes storage and builds each feed\'s transit network.',
      'Stop-to-street connections require every profile-specific snap filter to accept an edge. Interpolates transfers, optionally computes/serializes schedule-day trip-based transfers, then flushes graph/storage and stores/flushes the stop index.',
      'Sets gtfsStorage.stopIndex after the successful load or build branch.'],
     exception=['IllegalStateException: Existing transit storage was not loaded and ensureWriteAccess sees readOnly true; newly assigned instance storage objects already exist.',
                'RuntimeException with a transit-network-construction message: Any Exception escapes the construction try block (feed loading through optional transfer serialization). The existing-storage branch, write-access/create steps before try and flush/index operations after try are outside that catch.'])

spec(18,
     'Converts a transition partition into transit legs or a single walking leg according to '
     'the second transition\'s edge type. An input with at most one transition returns an empty '
     'list before consulting its graph or edge metadata.',
     ['path (List<Label.Transition>): Ordered transition labels/edges used for partition boundaries, timing and geometry; other constraints UNSPECIFIED.',
      'graph (Graph): Resolves street edges and constructs a walking Path; other constraints UNSPECIFIED.',
      'encodedValueLookup (EncodedValueLookup): Supplies instruction/detail encodings in the walking branch and recursive transfers.',
      'weighting (Weighting): Used by walking instructions/details and transfer-path reconstruction.',
      'tr (Translation): Used for walking instructions.',
      'requestedPathDetails (List<String>): Passed to walking path-detail calculation and recursive transfers; other constraints UNSPECIFIED.'],
     ['List<Trip.Leg>: Empty for path.size() <= 1.',
      'For an ENTER_PT second edge, a mutable list of completed transit legs and optional reconstructed transfer walk legs. Otherwise a singleton WalkLeg list.'],
     ['In transit mode BOARD starts/restarts a partition and sets boardTime; TRANSFER or LEAVE_TIME_EXPANDED_NETWORK completes it. BOARD/HOP/DWELL transitions feed stop construction; transit distance sums partition edge distances, and travel time uses the preceding transition time minus boardTime.',
      'Uses the first partition edge\'s trip descriptor/transfers, with transfers == 0 meaning same vehicle; missing scheduled trip headsign falls back to extra. A TRANSFER can change feed ID and recursively reconstruct skipped edges, appending only the first returned leg.',
      'In walking mode validates each transition from index one is HIGHWAY, feeds resolved edges into foot instructions with roundabout exits enabled, constructs a found Path, calculates details, and uses the first/last label timestamps for departure/arrival.'],
     exception=['IllegalStateException: path.size() > 1, its second edge is not ENTER_PT, and an iterated edge from index one is not HIGHWAY.'])

spec(19,
     'Map-matches the entries from a single GPX track using a resolved routing profile and '
     'returns debug JSON, extended JSON, GPX or normal routing JSON. Output modes have different '
     'postprocessing; normal/GPX processing explicitly clears merged-path errors.',
     ['gpx (Gpx): Supplies exactly one track, observations, optional start time and track name; other constraints UNSPECIFIED.',
      'uriInfo (UriInfo): Supplies request hints; other constraints UNSPECIFIED.',
      'minPathPrecision (double): Configures Ramer-Douglas-Peucker and enables response simplification only when positive, in normal/GPX processing.',
      'outType (String): gpx is recognized case-insensitively; debug and extended_json are exact matches; other values select normal JSON.',
      'instructions (boolean): Enables merged-path instructions, forced true for GPX.',
      'calcPoints (boolean): Passed to normal JSON serialization.',
      'enableElevation (boolean): Passed to extended/normal serialization or GPX generation.',
      'pointsEncoded (boolean): Controls extended/normal output serialization.',
      'pointsEncodedMultiplier (double): Passed to extended/normal geometry serialization.',
      'localeStr (String): Selects fallback translation in normal/GPX processing.',
      'profile (String): Supplied to profile resolution and replaced with its result.',
      'pathDetails (List<String>): Configures PathMerger details in normal/GPX processing; other constraints UNSPECIFIED.',
      'withRoute (boolean): Passed to GPX generation.', 'withTrack (boolean): Passed to GPX generation.',
      'enableTraversalKeys (boolean): Adds edge orientation keys only in normal JSON output.',
      'gpsAccuracy (double): Sets matching measurement-error sigma.'],
     'Response: HTTP OK with the selected entity and rounded elapsed-millisecond X-GH-Took header; GPX explicitly uses application/gpx+xml.',
     ['Rejects empty/multiple track lists before hint or matching setup. Resolves a profile using a hints copy with CH disabled, stores the result in working hints and removes legacy routing keys.',
      'Enables debug collection only for exact debug mode, extracts the track observations, performs matching and logs its measured distances/count/timing.',
      'debug returns matching.getDebugInfo directly; extended_json calls convertToTree directly. Other modes merge the single matched path with empty waypoints and requested instructions/details, then clear all responsePath errors.',
      'GPX uses track start time or the current time, the track name or empty string, and configured route/track flags. Normal JSON adds map_matching distance/time/original_distance and, when requested, traversal_keys from edge.getEdgeKey().'],
     pre=['The GPX track list must contain exactly one track; the target checks empty and multiple-track cases before matching.'],
     exception=['IllegalArgumentException: gpx.trk is empty, or, after the empty guard, contains more than one track.'])

spec(20,
     'Serializes the encoder\'s layers and features into vector-tile protobuf bytes. It skips '
     'features with initially empty geometry commands and optionally attempts one polygon '
     'simplification fallback when decoding those commands reveals invalid geometry.',
     'None', 'byte[]: The serialized Tile, including each iterated layer even if no feature survives.',
     ['Each layer gets version 2, its map key as name, all recorded keys/values and the configured extent. Values use string for String/BigDecimal/fallback objects, sint for Integer/Long, float for Float, double for Double/other Number and bool for Boolean.',
      'Each included feature receives its tags, nonnegative ID only, geometry type and geometry commands. Resets instance x/y to zero before computing each feature\'s commands, and again before computing fallback commands.',
      'Only when simplificationDistanceTolerance > 0 and type is POLYGON, decodes using extent/256.0 when autoScale, otherwise 1.0, then checks validity. If invalid, simplifies at twice the tolerance; an empty simplified geometry is skipped.',
      'Fallback type/commands are recomputed, but are not subjected to a second validity test or another empty-command guard. No blanket validity guarantee is made for the encoded output.'])

spec(21,
     'Builds scored alternative routes from existing forward/backward shortest-path-tree maps. '
     'Filters candidates by weight, plateau structure/length and actual shared best-path edge '
     'weight, then sorts accepted candidates and truncates after insertion.',
     ['bestPath (Path): Initial path; a not-found value takes the immediate singleton return.',
      'maxPaths (int): Initial ArrayList capacity and post-insertion truncation threshold; the method performs no explicit positivity validation.',
      'maxWeightFactor (double): Multiplies instance bestWeight for the candidate weight threshold.',
      'weightInfluence (double): Coefficient passed to calcSortBy for route weight.',
      'maxShareFactor (double): Strict upper bound on shared edge weight divided by instance bestWeight.',
      'shareInfluence (double): Coefficient passed to calcSortBy for shared edge weight.',
      'minPlateauFactor (double): Minimum plateauWeight/candidateWeight; plateauWeight must also be positive.',
      'plateauInfluence (double): Coefficient passed to calcSortBy for plateau weight.'],
     ['List<AlternativeInfo>: A singleton wrapping the supplied not-found path with zero score/share and no names when bestPath.isFound() is false.',
      'Otherwise the mutable scored alternative list resulting from candidate insertion/sorting/truncation, initially containing the supplied best path.'],
     ['For found paths, uses instance bestWeight rather than bestPath.getWeight() for thresholds and initial scoring; collects the best path\'s edge IDs for overlap accounting.',
      'Candidates require a backward entry. In edge-based traversal the backward parent can replace the meeting entry. Skips identical meeting-edge IDs, excessive combined visited/turn weight, forward roots and non-start plateau entries.',
      'Extends the plateau while the opposite tree follows the same parent/edge chain, then requires positive plateau weight and sufficient plateau ratio. Shared weight sums parent-chain weight increments whose edge ID occurs in the best path, with a strict share ratio comparison.',
      'Extracts a route only when its score is better than the current worst or the list has fewer than maxPaths entries. Sorts, checks the best AlternativeInfo is first, then truncates excess entries. The initial best path is inserted regardless of maxPaths; no universal positive-capacity assumption is introduced.'],
     exception=['IllegalStateException inside a candidate that passed earlier matching/weight filters: A reached forward-root check finds a missing required edge-based root parent, conflicting stored best root, a node-based root with a different source node, or a repeated node-based root.',
                'IllegalStateException: A non-root candidate passes plateau tests but fromSPTEntry.parent is null.',
                'IllegalStateException: An otherwise eligible small-share candidate requests the worst score while the alternatives list is empty; or sorting after insertion puts an entry other than bestAlt first.'])

spec(22,
     'Validates and emits Java text for a restricted Janino expression tree, recursively handling '
     'names, literals, unary/binary operations, method calls and parentheses. Records referenced '
     'variables and rewrites area tests and eligible enum comparisons.',
     ['rv (Java.Rvalue): Expression node being emitted; unsupported node kinds, including null, reach the final explicit rejection. Other constraints UNSPECIFIED.'],
     'String: Validated emitted Java text; it does not evaluate the expression.',
     ['Single-identifier names starting with IN_AREA_PREFIX are recorded and emitted as HELPER.in(this.<name>, edge). Other names must pass isValidIdentifier; that helper records validated identifiers whose first character is not uppercase. Literals are emitted using their stored token value.',
      'Only unary ! and - are accepted. Prefixing an operand already beginning with - inserts a separating space to avoid producing a decrement token.',
      'Allowed methods are ordinal, getDistance, contains, sqrt, abs, isRightHandTraffic and equals. Calls require a non-null AmbiguousName target with exactly two identifiers, at most one argument, and a parent among edge/Math/country or approved by the validator. Records the parent when not a specially allowed parent or when there are no arguments; recursively emits the optional argument.',
      'Allowed binary operators are ==, !=, <, >, <=, >=, &&, ||, *, +, -, / and %. Both operands are emitted first. When both are single names, the left validates as a variable, and the right equals its uppercase form, only ==/!= are accepted and a nonempty class-helper result prefixes the right-hand value.',
      'Parentheses are retained. guessedVariables may already be updated before a later recursive validation failure.'],
     pre=['The expression must use only the node kinds, names, operator sets and method-call shapes explicitly accepted by the reached validation branches.'],
     exception=['IllegalArgumentException: A reached name has other than one identifier or is neither an area-prefixed name nor validator-approved; a unary operator is not !/-; a binary operator is not allowed; or a method call fails the method/target/identifier-count/argument-count/parent checks.',
                'IllegalArgumentException: After both binary operands successfully emit, the single-name variable/uppercase-name pattern is met but its operator is neither == nor !=.',
                'IllegalArgumentException: The node reaches the final unsupported-expression branch.'])

spec(23,
     'Consumes one route edge and updates the accumulated maneuver instructions, including '
     'roundabout entry/exit handling, deferred link-road name fallback and short-connector '
     'U-turn merging. Maintains previous-edge, coordinate, orientation and road-label state '
     'for subsequent calls.',
     ['edge (EdgeIteratorState): Supplies oriented nodes, geometry, roundabout/road flags, labels, distance and weighting inputs; other constraints UNSPECIFIED.',
      'index (int): Not read by this implementation.', 'prevEdgeId (int): Not read by this implementation; instance prevEdge is used by the time-accumulation helper.'],
     'None - The function does not return a value.',
     ['Initializes the previous coordinate from the first base node when prevNode == -1, then derives the next orientation point from the adjacent node or first internal geometry point.',
      'For the first non-roundabout edge creates CONTINUE_ON_STREET, road/ref/destination/junction/ferry metadata and a heading rounded to two decimals. Marks a blank-named link road for deferred name fallback.',
      'On roundabout entry creates a RoundaboutInstruction, accounts for an entry-node exit and direction when a previous instruction exists, and then counts at most one non-roundabout exit at each adjacent node. On exit updates labels, angles/direction, ensures an exit count of at least one, optionally appends a ROUNDABOUT_EXIT instruction, and marks the current roundabout instruction exited.',
      'Outside roundabouts, deferred fallback occurs only for IGNORE, a major non-link road (motorway/trunk/primary/secondary/tertiary), a usable name/ref and no previous destination/ref/junction information. It updates name/ref and clears the pending flag.',
      'A non-IGNORE turn merges into a U-turn only for the explicit short-connector test: known preceding orientation, distance below MAX_U_TURN_DISTANCE, same-sign slight/ordinary/sharp turns, asymmetric edge acceptance, same road name and orientation difference strictly between 0.9*pi and 1.1*pi. Otherwise appends a new instruction.',
      'Appends all geometry points except the final adjacent point to the current instruction; accumulates distance and weighted time, using instance prevEdge for turn time. Finally updates previous coordinates, base-node/roundabout state and prevEdge.'],
     exception=['AssertionError when assertions are enabled: Geometry has more than two points and the previous latitude or longitude differs under Double.compare from the current base-node coordinate.'])

spec(24,
     'Validates an OSM edge segment, computes/smooths its elevation and distance, creates a '
     'graph edge and applies way parsers/metadata. Explicit distance repairs update counters; '
     'some late validation failures occur after the graph edge has already been created.',
     ['fromIndex (int): Nonnegative source tower-node index.', 'toIndex (int): Nonnegative destination tower-node index.',
      'pointList (PointList): Segment coordinates matching node-access dimension; elevations and simplification may modify this object. Sampling can replace the local point-list reference.',
      'way (ReaderWay): Supplies tags/ID and receives artificial way tags before edge parsing; other constraints UNSPECIFIED.',
      'nodeTags (List<Map<String, Object>>): One map per input point, supplied to artificial-tag creation; other constraints UNSPECIFIED.'],
     'None - The function does not return a value.',
     ['Validates node indices, dimensions and point/tag counts in that order. In 3D, reuses known tower elevations or looks them up and updates nodeAccess, looks up pillar elevations, and fills point elevations.',
      'Optionally samples long non-ferry 3D edges; applies ramer or moving_average smoothing, then optionally simplifies a point list larger than two before calculating distance.',
      'Distance below 0.001 becomes 0.001 and increments zeroCounter. NaN becomes 1 meter and increments bugCounter; infinite/over-maximum distance becomes BaseGraph.MAX_DIST_METERS and increments bugCounter. A total bugCounter above 30 aborts before artificial tags/edge creation.',
      'Sets artificial way tags, creates an edge with the repaired distance, applies way parsing/relation flags and nonempty key_values. For geometry with more than two points validates endpoints and stores internal pillars, then checks edge distance and records the reserved way-to-edge association.'],
     pre=['fromIndex and toIndex must be nonnegative; pointList dimension must equal nodeAccess dimension; pointList.size() must equal nodeTags.size(). These validations precede elevation processing.'],
     exception=['AssertionError: A negative endpoint index, then a dimension mismatch, then a point/tag-count mismatch, in that validation order.',
                'AssertionError: After initial checks, pointList is 3D and elevation smoothing is nonempty but neither ramer nor moving_average; earlier elevation updates/sampling may already have occurred.',
                'IllegalStateException: After distance normalization bugCounter > 30, before creating the edge.',
                'IllegalStateException from setArtificialWayTags: After distance/counter checks, a queried custom area with properties and a non-null ISO-3166-2 value splits into zero or more than two parts, or its country part cannot be resolved. Earlier artificial-tag writes are not rolled back.',
                'IllegalStateException from checkCoordinates: After edge creation/parsing, a point list larger than two has an endpoint latitude/longitude differing from the corresponding node by more than 1e-6.',
                'IllegalStateException from the final checkDistance: The created edge reports infinite distance, or, when distance is not above 2000000 meters, differs from its full-geometry calculated distance by more than one meter.'])

spec(25,
     'Deserializes a route JSON object into a ResponsePath, returning early if readErrors '
     'adds errors. Optional geometry controls whether instructions/details are read, while '
     'waypoint order and final distance/time are processed after that block.',
     ['objectMapper (ObjectMapper): Used by error/point deserialization and conversion of path details or point order; other constraints UNSPECIFIED.',
      'path (JsonNode): Route JSON with optional fields and distance/time on the non-error completion path; other constraints UNSPECIFIED.',
      'hasElevation (boolean): Controls point-list decoding/dimension and instruction point lists.',
      'turnDescription (boolean): Uses text and marks instructions raw when true; otherwise uses street_name as the instruction name.'],
     ['ResponsePath: An error-bearing object immediately after readErrors if any errors exist.',
      'Otherwise the assembled response with present optional fields, waypoint order and JSON distance/time.'],
     ['Uses multiplier 1e5 unless points_encoded is present/true AND points_encoded_multiplier exists. Applies this multiplier to snapped_waypoints and points decoding.',
      'Reads optional ascend, descend, weight and array-valued description. Instructions and details are ignored when points is absent.',
      'Instruction intervals include both endpoints. Constructs roundabout instructions with optional exit/exited/angle fields; via instructions receive successive counts starting at one; finish and ordinary instructions are selected by sign. Heading is copied only on an ordinary CONTINUE_ON_STREET instruction. With turnDescription true every instruction uses raw names.',
      'Copies per-instruction distance/time and converted path details. points_order is converted when present; otherwise builds identity order from response waypoint count. Finally sets distance and time from JSON.'],
     exception=['IllegalStateException: readErrors produced no errors, description exists, and it is not an array; any preceding optional waypoint/ascend/descend/weight processing has already occurred.'])

spec(26,
     'Builds normalized way key/value metadata and optionally computes whole-way distance and '
     'duration tags. The key_values map is installed before any distance-related early return; '
     'duration parse failures are logged and returned from normally.',
     ['way (ReaderWay): Supplies OSM tags/nodes and is mutated with key_values and conditional distance/duration tags; other constraints UNSPECIFIED.',
      'coordinateSupplier (WaySegmentParser.CoordinateSupplier): Used only when isCalculateWayDistance selects distance calculation.',
      'nodeTagSupplier (WaySegmentParser.NodeTagSupplier): Used for the first node\'s motorway-junction name when name parsing is enabled and the way is a nonempty motorway/motorway_link.'],
     'None - The function does not return a value.',
     ['When name parsing is enabled, selects the first nonempty normalized preferred-language name, name, is_sidepath:of:name or street:name; adds nonempty ref. A nondirectional destination/ref tag takes precedence over forward/backward values, with null for an absent directional side.',
      'If more than one way tag exists, converts string :conditional tags except maxspeed*/maxweight*: removes spaces, replaces bicycle with bike, changes colons in keys to underscores, truncates values with KVStorage.cutString and chooses directional KValue storage from forward/backward key substrings.',
      'Always replaces key_values with the newly built LinkedHashMap. Returns if isCalculateWayDistance is false (the base helper selects ferries), or logs/returns on NaN distance. Otherwise writes way_distance_2d before inspecting duration.',
      'For absent duration, may warn for a ferry longer than 500000 meters and returns. Catches any Exception from parseDuration, logs and returns. Also logs/returns if computed speed is below 0.1 km/h; otherwise writes duration_in_seconds. No clearing of a previously present distance/duration tag is performed by these early returns.'])

spec(27,
     'Fills missing little-endian signed-short elevation samples in the supplied byte array '
     'using a four-neighbor breadth-first propagation. Logs each original connected gap component '
     'with its size and tile-derived geographic centroid before changing samples.',
     ['data (byte[]): Shared backing bytes read/written through a little-endian ShortBuffer; Short.MIN_VALUE marks a gap. Other constraints UNSPECIFIED.',
      'w (int): Row width; inferred height is short-buffer capacity divided by w. No explicit width/dimension validation is performed.',
      'tileX (int): Tile x coordinate used only for logged centroid longitude.',
      'tileY (int): Tile y coordinate used only for logged centroid latitude.',
      'n (int): Tile-coordinate normalization factor used only for centroid logging; no explicit positivity validation is performed.'],
     'None - The function does not return a value.',
     ['Discovers/logs gap components with left/right/up/down adjacency. Seeds the fill queue in array order with missing samples bordering valid data.',
      'For each still-missing queued sample, averages currently valid four-neighbor values, including earlier filled values, rounds with Math.round and narrows to short, then queues unqueued missing neighbors. This is order-sensitive propagation rather than a simultaneous interpolation update.',
      'A queued sample with no valid neighbor is skipped. A completely missing tile has no seeds and remains missing; only successfully queued/reachable gaps are filled.'],
     invariant=['Every short sample initially different from Short.MIN_VALUE is preserved; the target writes only samples still equal to the missing-value marker.'])

spec(28,
     'Merges found route segments into a ResponsePath with summed metrics, optional instructions, '
     'points and path details. Not-found segments are skipped during accumulation and are reported '
     'as an error object in the returned response.',
     ['waypoints (PointList): Assigned to the result; checked against merged point indices only when all paths are found and waypoints is nonempty.',
      'paths (List<Path>): Ordered segments; original list position, not the next found segment, controls boundary-point removal and via-instruction replacement.',
      'evLookup (EncodedValueLookup): Passed to generated instructions and path details.',
      'tr (Translation): Supplies the full instruction list and instruction calculation; other constraints UNSPECIFIED.'],
     'ResponsePath: A newly assembled response; an empty paths list is not explicitly rejected and yields zero accumulated metrics.',
     ['Accumulates descriptions/time/weight and integer millimeter distances only from found paths. Enables instruction generation according to instance settings, replacing non-final segment finish instructions with numbered ViaInstructions when the segment instruction list is nonempty.',
      'When calcPoints or instructions are enabled, appends each found path\'s calculated points, removes its last point when its original path-list index is non-final, adds shifted details and waypoint indices, and appends a final endpoint index only for a found last list entry.',
      'Computes ascent/descent for nonempty 3D merged points, applies contextual instruction updates when enabled, and adds ConnectionNotFoundException to the response when any path was not found; this added error is not thrown.',
      'Sets all accumulated fields and input waypoints. Simplifies only when all paths are found, simplifyResponse is true, and points or instructions are enabled.'],
     exception=['IllegalStateException: allFound is true, input waypoints is nonempty, and one generated waypoint index points to merged latitude/longitude different from the corresponding waypoint. The check occurs before final field assignment/simplification.'])

spec(29,
     'Initializes this GraphHopper instance from configuration, updating storage, profiles, '
     'elevation, import, preparation and routing settings in sequence. Rejects removed/incompatible '
     'configuration options at their reached validation points; it does not roll back earlier changes.',
     ['ghConfig (GraphHopperConfig): Supplies configuration keys and profile list; explicit rejected/missing options are checked in the order described below. Other constraints UNSPECIFIED.'],
     'GraphHopper: This same instance after successful initialization.',
     ['Checks ensureNotLoaded before other work. A nonempty datareader.file updates osmFile. If configured graph.location and existing ghLocation are both empty, derives a folder from the OSM filename or rejects a missing file; then assigns graphHopperFolder to ghLocation even when the configured value is empty and an old location prevented that derivation branch.',
      'Updates custom-area, segment-size, storage/read-only/access maps, sorting, optional max-speed calculator and zipped-data settings. Storage type defaults through graph.dataaccess.default_type, graph.dataaccess, then RAM. dataaccess mmap preload map keys retain the preload. prefix after stripping graph.dataaccess.mmap.',
      'Resolves custom areas/models and sets profiles, reads encoded values and date-parser settings, chooses SimpleFSLockFactory only for exact simple, otherwise NativeFSLockFactory, and configures/installs elevation and sampling/smoothing settings.',
      'Initializes subnetwork and CH/LM preparation settings, validates ignored highway/profile-name combinations, then configures OSM names/language/simplification/workers, location index, urban density and routing limits/instructions.',
      'Active landmark count defaults to min(8, landmark count) and is checked only for exceeding landmark count. calcChecksums and skipProfileMatchCheck default to false on each call.'],
     pre=['The instance must not be fullyLoaded, as explicitly checked by ensureNotLoaded.',
          'At the respective reached checks, removed options must be absent; nonempty deprecated spatial_rules settings are rejected; a usable OSM filename is required only when both configured graph.location and old ghLocation are empty.',
          'import.osm.ignored_highways must exist. Its raw substring checks reject footway/path with a profile name containing foot/hike, and cycleway/path with a profile name containing mtb/bike. The chosen active landmark count must not exceed the preparation landmark count.'],
     exception=['IllegalStateException: fullyLoaded is true in the initial ensureNotLoaded call.',
                'IllegalArgumentException in reached source order: presence of routing.ch.disabling_allowed, routing.lm.disabling_allowed or osmreader.osm; or, after applying a nonempty datareader.file, both graph locations and osmFile are empty.',
                'IllegalArgumentException after earlier storage-setting changes: nonempty spatial_rules.location, spatial_rules.borders_directory or spatial_rules.max_bbox; subsequently, presence of graph.vehicles or graph.flag_encoders; subsequently, presence of graph.elevation.smoothing.',
                'IllegalArgumentException after elevation and CH/LM initialization: missing import.osm.ignored_highways, then its pedestrian/bicycle substring conflicts with profile names; finally, after subsequent import/index/routing settings, activeLandmarkCount exceeds lmPreparationHandler.getLandmarks().'])


NOTES = {
    0: 'Edge-based via rerouting and visited-node accounting differ from node-based CH; maxPaths is checked after addition.',
    3: 'Node-based CH matches traversal keys and does not use the edge-based second-path not-found guard.',
    5: 'Optional-limit precedence and guards; query annotations alone do not establish body-level numeric validation.',
    7: 'Walk-leg list mutation, first-stop duplication and numChanges=-1 without qualifying transit legs.',
    9: 'ADDED-trip departure uses the arrival event, not the departure event; sentinel and delay/clamping branches retained.',
    10: 'Slope guard skips inner neighbors and uses a floor; no universal no-steepening guarantee.',
    11: 'Cached return precedes visited reset and limits; source ignored when reusing the search.',
    13: 'checkArraySizes validates inside a varargs loop; zero-vararg weights-only check does not reject zero length.',
    14: 'Global delta cursor and first-ring winding; no idealized malformed-input validation or geometry repair.',
    15: 'Search/write exceptions are deferred to StreamingOutput, not all thrown by doGet before return.',
    16: 'Only first polling SocketTimeoutException is retried; outer catch wraps retry IOException.',
    17: 'Construction catch excludes existing-storage branch and later flush/index operations.',
    19: 'Mixed output-mode case sensitivity; normal and GPX clear response path errors.',
    20: 'Fallback geometry has no second validity or empty-command check.',
    21: 'Not-found result is singleton rather than empty; strict share comparison and post-insertion truncation.',
    23: 'Deferred link-name fallback, roundabout flags, U-turn strict thresholds and ignored formal arguments.',
    24: 'Elevation/graph writes can precede later errors; distance anomaly counter and checks retained.',
    25: 'Error-bearing JSON returns before path reads; instructions/details require points.',
    26: 'Early returns preserve any preexisting duration tag; parser exceptions become warnings and normal returns.',
    27: 'Valid samples unchanged; all-gap tiles remain gaps; propagation uses already filled neighbors.',
    28: 'Not-found path creates returned error metadata, not a thrown ConnectionNotFoundException.',
    29: 'Empty graph.location can overwrite old location; validation order and partial state changes retained.',
}


def build():
    original_bytes = INPUT.read_bytes()
    originals = json.loads(original_bytes)
    assert len(originals) == 30 and set(SPECS) == set(range(30))
    records = copy.deepcopy(originals)
    review = []
    for index, (entry, original) in enumerate(zip(records, originals)):
        path = Path(original['project_root']) / original['src_file']
        source = path.read_text()
        lines = source.splitlines()
        fragment = '\n'.join(lines[original['start_line'] - 1:original['end_line']])
        assert re.sub(r'\s+', '', fragment) == re.sub(r'\s+', '', original['code']), (index, original['name'])
        specification = SPECS[index]
        headings = re.findall(r'^(Functional Description|Args|Returns|Preconditions|Postconditions|Invariants|Exception):$',
                              specification, re.MULTILINE)
        assert tuple(headings) == SECTIONS
        entry.update(specification=specification, specification_status='ok')
        assert all(entry.get(key) == value for key, value in original.items())
        review.append(dict(index=index, name=original['name'], src_file=original['src_file'],
                           start_line=original['start_line'], end_line=original['end_line'],
                           source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                           source_fragment_sha256=hashlib.sha256(fragment.encode()).hexdigest(),
                           reviewed=True, notes=NOTES.get(index, 'Control flow, argument effects, state writes and explicit exceptions checked against source.')))
    OUT.mkdir(parents=True, exist_ok=True)
    output = OUT / 'graphhopper_specification.json'
    output.write_text(json.dumps(records, ensure_ascii=False, indent=2) + '\n')
    assert INPUT.read_bytes() == original_bytes
    validation = dict(total=30, successful=30, failed=0, original_fields_preserved=True,
                      original_dataset_unchanged=True, target_source_matches=30,
                      seven_sections_in_order=True, direct_source_reviewed=30,
                      model_api_called=False, input=str(INPUT.relative_to(ROOT)),
                      input_sha256=hashlib.sha256(original_bytes).hexdigest(),
                      output=str(output.relative_to(ROOT)),
                      output_sha256=hashlib.sha256(output.read_bytes()).hexdigest(),
                      review=review)
    helpers = [
        'core/src/main/java/com/graphhopper/routing/AbstractRoutingAlgorithm.java',
        'core/src/main/java/com/graphhopper/routing/AbstractBidirAlgo.java',
        'core/src/main/java/com/graphhopper/routing/util/PriorityCode.java',
        'client-hc/src/main/java/com/graphhopper/api/MatrixResponse.java',
        'web-bundle/src/main/java/com/graphhopper/resources/RouteResource.java',
    ]
    validation['additional_reviewed_sources'] = [
        dict(file=name, sha256=hashlib.sha256((ROOT / 'projects/graphhopper' / name).read_bytes()).hexdigest())
        for name in helpers]
    checks = Path(__file__).parent / 'semantic_checks.json'
    if checks.is_file():
        validation['extracted_java_semantic_checks'] = json.loads(checks.read_text())
    (OUT / 'specification_validation.json').write_text(json.dumps(validation, ensure_ascii=False, indent=2) + '\n')
    (Path(__file__).parent / 'review.json').write_text(json.dumps(validation, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({key: value for key, value in validation.items() if key != 'review'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    build()
