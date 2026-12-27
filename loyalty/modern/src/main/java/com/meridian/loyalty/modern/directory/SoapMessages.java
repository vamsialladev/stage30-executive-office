package com.meridian.loyalty.modern.directory;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Optional;

import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilder;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.parsers.ParserConfigurationException;

import com.meridian.loyalty.modern.rules.Level;
import org.w3c.dom.Document;
import org.w3c.dom.NodeList;
import org.xml.sax.ErrorHandler;
import org.xml.sax.SAXException;
import org.xml.sax.SAXParseException;

/** Writes the request and reads the answers of the member directory. */
final class SoapMessages {

    /** The answer is not one that this service can trust. */
    static final class UnreadableAnswer extends Exception {
        UnreadableAnswer(String message) {
            super(message);
        }
    }

    private static final String SOAP = "http://schemas.xmlsoap.org/soap/envelope/";
    private static final String DIRECTORY = "urn:meridian:member-directory:v1";
    private static final String NOT_FOUND = "MEMBER_NOT_FOUND";

    private SoapMessages() {
    }

    /** The member ID has been checked before: MC- and six digits, so nothing needs escaping. */
    static byte[] request(String memberId) {
        return ("""
                <?xml version="1.0" encoding="UTF-8"?>
                <soap:Envelope xmlns:soap="%s"><soap:Body>\
                <m:GetMemberRequest xmlns:m="%s"><m:memberId>%s</m:memberId></m:GetMemberRequest>\
                </soap:Body></soap:Envelope>
                """).formatted(SOAP, DIRECTORY, memberId).getBytes(StandardCharsets.UTF_8);
    }

    static String memberIdIn(byte[] message) throws UnreadableAnswer {
        return onlyText(parse(message), DIRECTORY, "memberId");
    }

    /** The level of this member, or empty if the answer is the fault MEMBER_NOT_FOUND. */
    static Optional<Level> levelIn(byte[] answer, String memberId) throws UnreadableAnswer {
        Document document = parse(answer);
        if (document.getElementsByTagNameNS(SOAP, "Fault").getLength() > 0) {
            if (onlyText(document, null, "faultstring").equals(NOT_FOUND)) {
                return Optional.empty();
            }
            throw new UnreadableAnswer("another fault");
        }
        if (!onlyText(document, DIRECTORY, "memberId").equals(memberId)) {
            throw new UnreadableAnswer("another member");
        }
        String level = onlyText(document, DIRECTORY, "level");
        for (Level known : Level.values()) {
            if (known.name().equals(level)) {
                return Optional.of(known);
            }
        }
        throw new UnreadableAnswer("unknown level");
    }

    private static String onlyText(Document document, String namespace, String name)
            throws UnreadableAnswer {
        NodeList found = document.getElementsByTagNameNS(namespace, name);
        if (found.getLength() != 1) {
            throw new UnreadableAnswer("not exactly one " + name);
        }
        return found.item(0).getTextContent();
    }

    private static Document parse(byte[] message) throws UnreadableAnswer {
        try {
            Document document = safeParser().parse(new ByteArrayInputStream(message));
            if (!SOAP.equals(document.getDocumentElement().getNamespaceURI())
                    || !"Envelope".equals(document.getDocumentElement().getLocalName())) {
                throw new UnreadableAnswer("not a SOAP message");
            }
            return document;
        } catch (SAXException | IOException unreadable) {
            throw new UnreadableAnswer("not readable XML");
        }
    }

    /** Refuses every document type, and so every entity from inside or outside (XXE). */
    private static DocumentBuilder safeParser() {
        try {
            DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
            factory.setNamespaceAware(true);
            factory.setXIncludeAware(false);
            factory.setExpandEntityReferences(false);
            factory.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true);
            factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_DTD, "");
            factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");
            DocumentBuilder parser = factory.newDocumentBuilder();
            parser.setErrorHandler(new QuietErrors());
            return parser;
        } catch (ParserConfigurationException impossible) {
            throw new IllegalStateException("The XML parser cannot be made safe", impossible);
        }
    }

    /** Without this, the parser prints to standard error. */
    private static final class QuietErrors implements ErrorHandler {
        @Override
        public void warning(SAXParseException warning) {
            // A warning does not make an answer unreadable.
        }

        @Override
        public void error(SAXParseException error) throws SAXException {
            throw error;
        }

        @Override
        public void fatalError(SAXParseException error) throws SAXException {
            throw error;
        }
    }
}
